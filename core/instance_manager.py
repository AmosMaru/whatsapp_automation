import asyncio
from typing import Dict, Optional
from core.whatsapp_client import WhatsAppClient
from core.session_manager import SessionManager
import logging

logger = logging.getLogger(__name__)

class InstanceManager:
    """Manages multiple WhatsApp instances with persistent browser processes"""
    
    def __init__(self, session_manager: SessionManager):
        self.instances: Dict[str, WhatsAppClient] = {}
        self.session_manager = session_manager
        self.locks: Dict[str, asyncio.Lock] = {}
        self.background_tasks: Dict[str, asyncio.Task] = {}
    
    def _get_lock(self, instance_id: str) -> asyncio.Lock:
        """Get or create a lock for an instance"""
        if instance_id not in self.locks:
            self.locks[instance_id] = asyncio.Lock()
        return self.locks[instance_id]
    
    async def _keep_browser_alive(self, instance_id: str):
        """Background task to keep browser alive"""
        try:
            logger.info(f"[{instance_id}] Browser keepalive task started")
            while instance_id in self.instances:
                await asyncio.sleep(5)
                
                # Periodic health check
                client = self.instances.get(instance_id)
                if client and client.page and not client.page.is_closed():
                    # Keep session alive by checking state
                    try:
                        await client.get_connection_state()
                    except Exception as e:
                        logger.warning(f"[{instance_id}] Health check failed: {e}")
                else:
                    logger.warning(f"[{instance_id}] Browser appears dead, stopping keepalive")
                    break
                    
        except asyncio.CancelledError:
            logger.info(f"[{instance_id}] Keepalive task cancelled")
        except Exception as e:
            logger.error(f"[{instance_id}] Keepalive task error: {e}")
    
    async def create_instance(self, instance_id: str, restore_session: bool = True, headless: bool = True) -> dict:
        """Create a new WhatsApp instance"""
        async with self._get_lock(instance_id):
            if instance_id in self.instances:
                raise Exception(f"Instance {instance_id} already exists")
            
            client = WhatsAppClient(instance_id)
            
            try:
                # Try to restore session if available
                session_data = None
                if restore_session:
                    session_data = self.session_manager.load_session(instance_id)
                
                # Initialize browser
                await client.initialize(session_data=session_data, headless=headless)
                
                # Store instance BEFORE any awaits
                self.instances[instance_id] = client
                
                # Start background keepalive task
                task = asyncio.create_task(self._keep_browser_alive(instance_id))
                self.background_tasks[instance_id] = task
                
                logger.info(f"[{instance_id}] Instance created and keepalive started")
                
                # Check if already authenticated
                if session_data and await client.is_authenticated():
                    logger.info(f"Instance {instance_id} restored from session")
                    return {
                        "instance_id": instance_id,
                        "status": "connected",
                        "qr_required": False
                    }
                
                # Need QR code
                qr_code = await client.wait_for_qr(timeout=60)
                
                if qr_code is None:
                    # Already authenticated
                    return {
                        "instance_id": instance_id,
                        "status": "connected",
                        "qr_required": False
                    }
                
                return {
                    "instance_id": instance_id,
                    "status": "qr_ready",
                    "qr_required": True,
                    "qr_code": qr_code
                }
                
            except Exception as e:
                logger.error(f"Failed to create instance {instance_id}: {e}")
                
                # Cleanup on failure
                if instance_id in self.instances:
                    await self._cleanup_instance(instance_id)
                
                raise
    
    async def _cleanup_instance(self, instance_id: str):
        """Internal cleanup helper"""
        try:
            # Cancel keepalive task
            if instance_id in self.background_tasks:
                self.background_tasks[instance_id].cancel()
                try:
                    await self.background_tasks[instance_id]
                except asyncio.CancelledError:
                    pass
                del self.background_tasks[instance_id]
            
            # Close client
            if instance_id in self.instances:
                client = self.instances[instance_id]
                await client.close()
                del self.instances[instance_id]
            
            # Remove lock
            if instance_id in self.locks:
                del self.locks[instance_id]
                
        except Exception as e:
            logger.error(f"Error during cleanup of {instance_id}: {e}")
    
    async def wait_for_auth(self, instance_id: str, timeout: int = 120) -> bool:
        """Wait for instance to be authenticated"""
        client = self.get_instance(instance_id)
        success = await client.wait_for_authentication(timeout)
        
        if success:
            # Save session after successful auth
            try:
                session_data = await client.save_session()
                self.session_manager.save_session(instance_id, session_data)
            except Exception as e:
                logger.error(f"Failed to save session for {instance_id}: {e}")
        
        return success
    
    def get_instance(self, instance_id: str) -> WhatsAppClient:
        """Get an existing instance"""
        if instance_id not in self.instances:
            raise Exception(f"Instance {instance_id} not found")
        return self.instances[instance_id]
    
    async def send_message(self, instance_id: str, phone: str, message: str) -> dict:
        """Send message via an instance"""
        client = self.get_instance(instance_id)
        return await client.send_message(phone, message)
    
    async def get_instance_status(self, instance_id: str) -> dict:
        """Get status of an instance"""
        if instance_id not in self.instances:
            return {"instance_id": instance_id, "status": "not_found"}
        
        client = self.instances[instance_id]
        health = await client.get_health()
        return health
    
    async def save_instance_session(self, instance_id: str):
        """Manually save instance session"""
        client = self.get_instance(instance_id)
        session_data = await client.save_session()
        self.session_manager.save_session(instance_id, session_data)
    
    async def close_instance(self, instance_id: str, save_session: bool = True):
        """Close and cleanup an instance"""
        async with self._get_lock(instance_id):
            if instance_id not in self.instances:
                raise Exception(f"Instance {instance_id} not found")
            
            client = self.instances[instance_id]
            
            if save_session:
                try:
                    session_data = await client.save_session()
                    self.session_manager.save_session(instance_id, session_data)
                except Exception as e:
                    logger.error(f"Failed to save session for {instance_id}: {e}")
            
            await self._cleanup_instance(instance_id)
            logger.info(f"Instance {instance_id} closed")
    
    async def logout_instance(self, instance_id: str):
        """Logout and delete instance session"""
        client = self.get_instance(instance_id)
        await client.logout()
        self.session_manager.delete_session(instance_id)
        await self.close_instance(instance_id, save_session=False)
    
    def list_instances(self) -> list[str]:
        """List all active instance IDs"""
        return list(self.instances.keys())
    
    async def close_all(self):
        """Close all instances"""
        instance_ids = list(self.instances.keys())
        for instance_id in instance_ids:
            try:
                await self.close_instance(instance_id)
            except Exception as e:
                logger.error(f"Error closing instance {instance_id}: {e}")