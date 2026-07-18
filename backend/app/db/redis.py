import redis.asyncio as aioredis
from typing import Tuple, List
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

    async def get_active_filters(self) -> Tuple[List[str], List[str]]:
        """
        Loads the active_countries and active_industries sets from Redis.
        """
        client = self.get_client()
        active_countries = await client.smembers("active_countries")
        active_industries = await client.smembers("active_industries")
        return list(active_countries or []), list(active_industries or [])

    async def sync_active_filters(self, countries: List[str], industries: List[str]) -> None:
        """
        Synchronizes filter lists back to Redis sets.
        """
        client = self.get_client()
        if countries:
            await client.sadd("active_countries", *countries)
        if industries:
            await client.sadd("active_industries", *industries)

    async def queue_raw_batch(
        self,
        batch_id: str,
        trace_id: str,
        source: str,
        count: int,
        file_path: str,
        fetched_at: str
    ) -> None:
        """
        Queues a batch to the Redis stream `queue:raw_batches`.
        """
        client = self.get_client()
        await client.xadd(
            "queue:raw_batches",
            {
                "batch_id": batch_id,
                "trace_id": trace_id,
                "source": source,
                "article_count": str(count),
                "file_path": file_path,
                "fetched_at": fetched_at
            }
        )

redis_client = RedisClient()
