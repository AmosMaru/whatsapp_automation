import json
import redis
from typing import Optional
import logging

logger = logging.getLogger(__name__)

class SessionManager:
    def __init__(self, redis_host: str = 'localhost', redis_port: int = 6379):
        self.redis_client = redis.Redis(
            host=redis_host,
            port=redis_port,
            decode_responses=False,  # Keep binary for session data
            socket_connect_timeout=5,
            socket_keepalive=True
        )
    
    def save_session(self, instance_id: str, session_data: dict, ttl: int = 604800):
        """Save session data to Redis (default 7 days TTL)"""
        try:
            key = f"session:{instance_id}"
            data = json.dumps(session_data)
            self.redis_client.setex(key, ttl, data)
            logger.info(f"Session saved for {instance_id}")
        except Exception as e:
            logger.error(f"Failed to save session for {instance_id}: {e}")
            raise
    
    def load_session(self, instance_id: str) -> Optional[dict]:
        """Load session data from Redis"""
        try:
            key = f"session:{instance_id}"
            data = self.redis_client.get(key)
            
            if data:
                logger.info(f"Session loaded for {instance_id}")
                return json.loads(data)
            
            logger.info(f"No session found for {instance_id}")
            return None
            
        except Exception as e:
            logger.error(f"Failed to load session for {instance_id}: {e}")
            return None
    
    def delete_session(self, instance_id: str):
        """Delete session data"""
        try:
            key = f"session:{instance_id}"
            self.redis_client.delete(key)
            logger.info(f"Session deleted for {instance_id}")
        except Exception as e:
            logger.error(f"Failed to delete session for {instance_id}: {e}")
    
    def session_exists(self, instance_id: str) -> bool:
        """Check if session exists"""
        key = f"session:{instance_id}"
        return self.redis_client.exists(key) > 0
    
    def get_all_instance_ids(self) -> list[str]:
        """Get all instance IDs that have sessions"""
        keys = self.redis_client.keys("session:*")
        return [key.decode('utf-8').replace("session:", "") for key in keys]