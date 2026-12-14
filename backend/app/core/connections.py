from redis import asyncio as redis_asyncio
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings


redis_client = redis_asyncio.from_url(
    settings.REDIS_URL,
    encoding="utf-8",
    decode_responses=True,
)

database_engine = create_async_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
)
