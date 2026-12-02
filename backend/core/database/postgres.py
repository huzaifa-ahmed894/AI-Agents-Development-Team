import os
import uuid
from datetime import datetime, timezone
from functools import cache
from typing import Optional

from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel, create_engine


class Run(SQLModel, table=True):
    __tablename__ = "runs"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    parent_id: Optional[uuid.UUID] = Field(default=None, foreign_key="runs.id", ondelete="SET NULL")
    message: str
    answer: str
    plan: str
    review: str
    approved: bool
    attempts: int
    files: dict = Field(sa_column=Column(JSONB, nullable=False))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def normalize_url(url: str) -> str:
    # Railway/Heroku style URLs use postgres:// or postgresql://; we need the psycopg driver.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@cache  # connects on first use, so tests and `/health` never need a database
def engine():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set.")
    # pool_pre_ping + pool_recycle: hosted Postgres drops idle connections, which
    # otherwise shows up as random 500s after a quiet period.
    e = create_engine(normalize_url(url), pool_pre_ping=True, pool_recycle=300, pool_size=5, max_overflow=5)
    SQLModel.metadata.create_all(e)  # creates the runs table if it doesn't exist
    return e
