import redis.asyncio as aioredis

client: aioredis.Redis | None = None


async def init_redis(dsn: str) -> aioredis.Redis:
    global client
    client = await aioredis.from_url(
        dsn,
        decode_responses=True,
    )
    return client


async def close_redis():
    global client
    if client:
        await client.close()
        client = None


def get_cache() -> aioredis.Redis:
    assert client is not None, "Redis not initialized"
    return client
