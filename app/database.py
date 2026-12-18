from contextlib import asynccontextmanager
from typing import AsyncIterator

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from app.config import settings


@asynccontextmanager
async def get_connection() -> AsyncIterator[AsyncConnection]:
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured")
    async with await AsyncConnection.connect(settings.database_url, row_factory=dict_row) as conn:
        yield conn
