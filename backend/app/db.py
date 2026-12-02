from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


# The database is far from this server (about 200 ms per round trip), so the pool is
# tuned to avoid extra round trips:
# - pool_pre_ping is off: it ran an extra "SELECT 1" round trip on every request.
#   pool_recycle replaces connections before they get old enough to be dropped by
#   the server, which is the problem pre-ping was guarding against.
# - pool_size 10 keeps enough connections open for the parallel requests a page makes;
#   with the default 5, the extra ones were opened (about 1 s each) and closed again.
# - pool_use_lifo reuses the most recently used connections, which are known to be alive.
engine = create_engine(
    settings.database_url,
    pool_pre_ping=False,
    pool_recycle=240,
    pool_size=10,
    max_overflow=10,
    pool_timeout=15,
    pool_use_lifo=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()