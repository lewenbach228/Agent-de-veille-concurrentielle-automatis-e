import asyncpg
from pgvector.asyncpg import register_vector

pool: asyncpg.Pool | None = None


async def init_db(dsn: str) -> asyncpg.Pool:
    global pool
    pool = await asyncpg.create_pool(
        dsn=dsn,
        min_size=2,
        max_size=10,
    )
    async with pool.acquire() as conn:
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await register_vector(conn)

        await conn.execute("DROP TABLE IF EXISTS competitor_cache CASCADE")
        await conn.execute("""
            CREATE TABLE competitor_cache (
                id SERIAL PRIMARY KEY,
                url TEXT UNIQUE,
                company_name TEXT,
                last_scraped_at TIMESTAMPTZ DEFAULT NOW(),
                cache_data JSONB,
                embedding vector(1536)
            )
        """)

        await conn.execute("""
            CREATE TABLE IF NOT EXISTS research_history (
                id SERIAL PRIMARY KEY,
                user_id TEXT NOT NULL,
                url TEXT NOT NULL,
                company_name TEXT,
                summary TEXT,
                analysis JSONB,
                embedding vector(1536),
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_competitor_cache_url
            ON competitor_cache (url)
        """)

    return pool


async def close_db():
    global pool
    if pool:
        await pool.close()
        pool = None


def get_pool() -> asyncpg.Pool:
    assert pool is not None, "Database not initialized"
    return pool
