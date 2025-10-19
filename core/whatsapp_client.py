from playwright.async_api import async_playwright, Browser, BrowserContext, Page
import asyncio
import json
import base64
from typing import Optional, Callable
import logging

logger = logging.getLogger(__name__)

class WhatsAppClient:
    def __init__(self, instance_id: str):
        self.instance_id = instance_id
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self.is_ready = False
        
    async def initialize(self, session_data: Optional[dict] = None, headless: bool = False):
        """Initialize browser with optional session restoration"""
        try:
            self.playwright = await async_playwright().start()

            # Use launch_persistent_context instead of launch + new_context
            # This is more stable on macOS and avoids the TargetClosedError
            import tempfile
            import os
            user_data_dir = os.path.join(tempfile.gettempdir(), f'whatsapp_session_{self.instance_id}')

            context_options = {
                'headless': False,
                'args': ['--disable-blink-features=AutomationControlled'],
                'viewport': {'width': 1280, 'height': 720},
                'locale': 'en-US',
                'timeout': 60000,
                'channel': 'chrome'  # Use system Chrome instead of bundled Chromium (fixes macOS segfault)
            }

            # Note: launch_persistent_context doesn't support storage_state parameter
            # The persistent context automatically saves/restores session via user_data_dir

            logger.info(f"[{self.instance_id}] Launching persistent browser context...")

            self.context = await self.playwright.chromium.launch_persistent_context(
                user_data_dir,
                **context_options
            )

            logger.info(f"[{self.instance_id}] Browser context launched")

            # Get the browser instance from context
            self.browser = self.context.browser

            # Get or create the first page
            pages = self.context.pages
            if pages:
                self.page = pages[0]
                logger.info(f"[{self.instance_id}] Using existing page")
            else:
                self.page = await self.context.new_page()
                logger.info(f"[{self.instance_id}] New page created")

            # Set up page error handlers
            self.page.on("crash", lambda: logger.error(f"[{self.instance_id}] Page crashed"))
            self.page.on("close", lambda: logger.info(f"[{self.instance_id}] Page closed event"))

            # Set longer timeout
            self.page.set_default_timeout(60000)

            # Navigate to WhatsApp Web
            logger.info(f"[{self.instance_id}] Navigating to WhatsApp Web...")

            response = await self.page.goto(
                'https://web.whatsapp.com',
                wait_until='domcontentloaded',
                timeout=60000
            )

            if not response or not response.ok:
                raise Exception(f"Failed to load WhatsApp Web: {response.status if response else 'No response'}")

            logger.info(f"[{self.instance_id}] WhatsApp Web loaded successfully")

            # Wait for page to stabilize
            await asyncio.sleep(2)

        except Exception as e:
            logger.error(f"[{self.instance_id}] Failed to initialize: {e}")
            await self.close()
            raise
    
    async def wait_for_qr(self, timeout: int = 60) -> str:
        """Wait for QR code and return it as base64"""
        try:
            logger.info(f"[{self.instance_id}] Waiting for QR code...")
            
            # Check if page is still active
            if not self.page or self.page.is_closed():
                raise Exception("Page is closed")
            
            # Wait for either QR code or chat list (already authenticated)
            qr_selector = 'canvas[aria-label*="Scan"]'
            chat_selector = '[data-testid="chat-list"]'
            
            try:
                # Wait for either selector
                await self.page.wait_for_selector(
                    f'{qr_selector}, {chat_selector}',
                    timeout=timeout * 1000,
                    state='visible'
                )

                # Check if already authenticated
                is_chat_list = await self.page.query_selector(chat_selector)
                if is_chat_list:
                    logger.info(f"[{self.instance_id}] Already authenticated")
                    self.is_ready = True
                    return None  # No QR needed
                
                # Get QR code
                qr_element = await self.page.query_selector(qr_selector)
                if not qr_element:
                    raise Exception("QR element not found")
                
                # Wait a moment for QR to fully render
                await asyncio.sleep(1)
                
                qr_screenshot = await qr_element.screenshot()
                qr_base64 = base64.b64encode(qr_screenshot).decode('utf-8')
                
                logger.info(f"[{self.instance_id}] QR code captured")
                return qr_base64
                
            except Exception as e:
                # Take a screenshot for debugging
                if self.page and not self.page.is_closed():
                    try:
                        await self.page.screenshot()
                        logger.error(f"[{self.instance_id}] Screenshot saved for debugging")
                    except Exception:
                        pass
                raise Exception(f"QR code not found: {e}")
            
        except Exception as e:
            logger.error(f"[{self.instance_id}] QR code error: {e}")
            raise
    
    async def wait_for_authentication(self, timeout: int = 120) -> bool:
        """Wait for user to scan QR and authenticate"""
        try:
            logger.info(f"[{self.instance_id}] Waiting for authentication...")
            
            if not self.page or self.page.is_closed():
                raise Exception("Page is closed")
            
            # Wait for main chat interface to appear
            await self.page.wait_for_selector(
                '[data-testid="chat-list"]',
                timeout=timeout * 1000,
                state='visible'
            )
            
            self.is_ready = True
            logger.info(f"[{self.instance_id}] Authenticated successfully")
            
            # Give it a moment to fully load
            await asyncio.sleep(2)
            
            return True
            
        except Exception as e:
            logger.error(f"[{self.instance_id}] Authentication timeout: {e}")
            return False
    
    async def is_authenticated(self) -> bool:
        """Check if WhatsApp is authenticated"""
        try:
            if not self.page or self.page.is_closed():
                return False

            chat_list = await self.page.query_selector('[data-testid="chat-list"]')
            return chat_list is not None
        except Exception:
            return False
    
    async def get_connection_state(self) -> str:
        """Get current connection state"""
        try:
            if not self.page or self.page.is_closed():
                return "disconnected"
            
            # Check for QR code
            qr_exists = await self.page.query_selector('canvas[aria-label*="Scan"]')
            if qr_exists:
                return "qr_ready"
            
            # Check if authenticated
            if await self.is_authenticated():
                return "connected"
            
            # Check for loading state
            loading = await self.page.query_selector('[data-testid="startup-progress-bar"]')
            if loading:
                return "loading"
            
            return "unknown"
            
        except Exception as e:
            logger.error(f"[{self.instance_id}] Error checking state: {e}")
            return "error"
    
    async def send_message(self, phone: str, message: str, retry: int = 3) -> dict:
        """Send a message to a phone number"""
        if not await self.is_authenticated():
            raise Exception("Not authenticated")
        
        for attempt in range(retry):
            try:
                logger.info(f"[{self.instance_id}] Sending message to {phone} (attempt {attempt + 1})")
                
                # Navigate to chat
                await self.page.goto(
                    f'https://web.whatsapp.com/send?phone={phone}',
                    wait_until='domcontentloaded',
                    timeout=30000
                )
                
                # Wait for message input box
                input_selector = '[contenteditable="true"][data-tab="10"]'
                await self.page.wait_for_selector(input_selector, timeout=15000)
                
                # Type message
                await self.page.fill(input_selector, message)
                await asyncio.sleep(0.5)
                
                # Send message
                await self.page.keyboard.press('Enter')
                
                # Wait for message to be sent
                await asyncio.sleep(2)
                
                logger.info(f"[{self.instance_id}] Message sent to {phone}")
                return {
                    "success": True,
                    "phone": phone,
                    "message": message
                }
                
            except Exception as e:
                logger.warning(f"[{self.instance_id}] Send attempt {attempt + 1} failed: {e}")
                if attempt == retry - 1:
                    raise Exception(f"Failed to send message after {retry} attempts: {e}")
                await asyncio.sleep(2)
    
    async def save_session(self) -> dict:
        """Save session state for persistence"""
        if not self.context:
            raise Exception("No active context to save")

        try:
            session_state = await self.context.storage_state()
            logger.info(f"[{self.instance_id}] Session saved")
            return session_state
        except Exception as e:
            raise Exception(f"Failed to save session: {e}")
    
    async def get_health(self) -> dict:
        """Get instance health status"""
        is_browser_active = False
        if self.browser:
            try:
                is_browser_active = self.browser.is_connected()
            except Exception:
                is_browser_active = False
        
        return {
            "instance_id": self.instance_id,
            "is_ready": self.is_ready,
            "browser_active": is_browser_active,
            "page_active": self.page is not None and not self.page.is_closed() if self.page else False,
            "state": await self.get_connection_state() if self.page and not self.page.is_closed() else "disconnected"
        }
    
    async def close(self):
        """Clean up resources"""
        try:
            logger.info(f"[{self.instance_id}] Starting cleanup...")

            # Close page
            if self.page:
                try:
                    if not self.page.is_closed():
                        await self.page.close()
                        logger.info(f"[{self.instance_id}] Page closed")
                except Exception as e:
                    logger.warning(f"[{self.instance_id}] Error closing page: {e}")

            # Close context
            if self.context:
                try:
                    await self.context.close()
                    logger.info(f"[{self.instance_id}] Context closed")
                except Exception as e:
                    logger.warning(f"[{self.instance_id}] Error closing context: {e}")

            # Close browser
            if self.browser:
                try:
                    if self.browser.is_connected():
                        await self.browser.close()
                        logger.info(f"[{self.instance_id}] Browser closed")
                except Exception as e:
                    logger.warning(f"[{self.instance_id}] Error closing browser: {e}")

            # Stop playwright
            if self.playwright:
                try:
                    await self.playwright.stop()
                    logger.info(f"[{self.instance_id}] Playwright stopped")
                except Exception as e:
                    logger.warning(f"[{self.instance_id}] Error stopping playwright: {e}")

            logger.info(f"[{self.instance_id}] Cleanup completed")

        except Exception as e:
            logger.error(f"[{self.instance_id}] Error during cleanup: {e}")