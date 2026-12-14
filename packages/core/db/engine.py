from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from urllib.parse import urlparse

from sqlalchemy import DateTime, Dialect, TypeDecorator, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def utcnow() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Store UTC datetimes in MySQL/MariaDB DATETIME(6) and return tz-aware UTC."""

    impl = DateTime(timezone=False)
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect):  # type: ignore[no-untyped-def]
        if dialect.name == "mysql":
            from sqlalchemy.dialects.mysql import DATETIME

            return dialect.type_descriptor(DATETIME(fsp=6))
        return dialect.type_descriptor(DateTime(timezone=False))

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


def validate_mysql_url(database_url: str) -> str:
    """Enforce MySQL + PyMySQL and forbid root account or non-MySQL dialects."""
    url = database_url.strip()
    if not url:
        raise ValueError("DATABASE_URL is not configured.")
    parsed = urlparse(url)
    if parsed.scheme != "mysql+pymysql":
        raise ValueError(
            f"Unsupported database scheme '{parsed.scheme}'. "
            "Only 'mysql+pymysql://' (XAMPP MySQL/MariaDB) is allowed."
        )
    if (parsed.username or "").lower() == "root":
        raise ValueError("The application must never use the MySQL 'root' account.")
    return url


def create_db_engine(database_url: str, *, echo: bool = False) -> Engine:
    """Create a SQLAlchemy 2 Engine configured for XAMPP MySQL/MariaDB."""
    validated_url = validate_mysql_url(database_url)
    return create_engine(
        validated_url,
        echo=echo,
        future=True,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Build a short-transaction sessionmaker."""
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@contextmanager
def session_scope(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """Provide a short transactional scope around a series of operations."""
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
