"""SQLite engine + session factory.

WAL mode enabled at connect time so the scheduler, CLI, and web app can share
the DB without write/read contention. SQLite's default rollback-journal mode
gives us the classic "database is locked" errors when APScheduler is writing
jobs while the CLI reads.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from sentinel.config import DB_PATH

# Tests and tooling can override via SENTINEL_DB_URL, e.g. `sqlite:////tmp/foo.db`
# or `sqlite://` for an in-memory DB. Falls back to the project data dir.
DB_URL = os.environ.get("SENTINEL_DB_URL") or f"sqlite:///{DB_PATH}"

engine: Engine = create_engine(
    DB_URL,
    future=True,
    echo=False,
    connect_args={"check_same_thread": False, "timeout": 15.0},
)


@event.listens_for(engine, "connect")
def _enable_sqlite_pragmas(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def get_session() -> Session:
    """Return a raw session. Caller owns close/commit."""
    return SessionLocal()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Context-managed session with auto-commit / rollback."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
