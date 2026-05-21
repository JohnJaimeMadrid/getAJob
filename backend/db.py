import os

import asyncpg

_pool: asyncpg.Pool | None = None


async def connect() -> None:
    global _pool
    url = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
    _pool = await asyncpg.create_pool(url, min_size=2, max_size=10)


async def disconnect() -> None:
    if _pool:
        await _pool.close()


def get_pool() -> asyncpg.Pool:
    assert _pool is not None, "DB pool not initialised — lifespan not running?"
    return _pool
