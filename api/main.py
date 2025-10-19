from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel
from typing import Optional, List
from core.instance_manager import InstanceManager
from core.session_manager import SessionManager
import logging

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

app = FastAPI(title="WhatsApp Instance Service")

# Initialize managers
session_manager = SessionManager()
instance_manager = InstanceManager(session_manager)

# Pydantic models
class CreateInstanceRequest(BaseModel):
    instance_id: str
    restore_session: bool = True
    headless: bool = True  # Add this parameter

class SendMessageRequest(BaseModel):
    phone: str
    message: str

# API Routes
@app.post("/instances")
async def create_instance(request: CreateInstanceRequest):
    """Create a new WhatsApp instance"""
    try:
        result = await instance_manager.create_instance(
            request.instance_id,
            restore_session=request.restore_session,
            headless=request.headless  # Pass it through
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/instances/{instance_id}/auth")
async def wait_for_authentication(instance_id: str, timeout: int = 120):
    """Wait for instance to be authenticated after QR scan"""
    try:
        success = await instance_manager.wait_for_auth(instance_id, timeout)
        if success:
            return {"instance_id": instance_id, "status": "authenticated"}
        else:
            raise HTTPException(status_code=408, detail="Authentication timeout")
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/instances/{instance_id}/status")
async def get_instance_status(instance_id: str):
    """Get status of an instance"""
    try:
        status = await instance_manager.get_instance_status(instance_id)
        return status
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.post("/instances/{instance_id}/messages")
async def send_message(instance_id: str, request: SendMessageRequest):
    """Send a message via an instance"""
    try:
        result = await instance_manager.send_message(
            instance_id,
            request.phone,
            request.message
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/instances/{instance_id}/session/save")
async def save_session(instance_id: str):
    """Manually save instance session"""
    try:
        await instance_manager.save_instance_session(instance_id)
        return {"status": "saved"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.delete("/instances/{instance_id}")
async def close_instance(instance_id: str, save_session: bool = True):
    """Close an instance"""
    try:
        await instance_manager.close_instance(instance_id, save_session=save_session)
        return {"status": "closed"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/instances/{instance_id}/logout")
async def logout_instance(instance_id: str):
    """Logout instance and delete session"""
    try:
        await instance_manager.logout_instance(instance_id)
        return {"status": "logged_out"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/instances")
async def list_instances():
    """List all active instances"""
    instances = instance_manager.list_instances()
    return {"instances": instances, "count": len(instances)}

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy"}

# Shutdown handler
@app.on_event("shutdown")
async def shutdown_event():
    """Close all instances on shutdown"""
    await instance_manager.close_all()
