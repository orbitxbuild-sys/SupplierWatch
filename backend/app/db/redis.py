import redis.asyncio as aioredis
from app.core.config import settings

class RedisClient:
    def __init__(self):
        self.redis = None

    def get_client(self) -> aioredis.Redis:
        """
        Initializes and returns the Redis client.
        """
        if not self.redis:
            self.redis = aioredis.from_url(settings.redis_url_resolved, decode_responses=True)
        return self.redis

    async def check_connection(self) -> bool:
        """
        Verifies connectivity by pinging the Redis server.
        """
        try:
            # Check if using default placeholders
            if "your-instance.upstash.io" in settings.redis_url_resolved:
                raise ValueError("REDIS_URL is configured as a placeholder.")
                
            client = self.get_client()
            await client.ping()
            return True
        except Exception as e:
            print(f"Redis Connection Error: {e}")
            return False

redis_client = RedisClient()
