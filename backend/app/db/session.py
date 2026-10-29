"""
Database session management and engine configuration for FindNest.
Includes automatic IPv4 connection pooler fallback for Supabase and local PostgreSQL fallback.
"""
import logging
import re
from typing import Generator
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, Session
from app.core.config import settings

logger = logging.getLogger(__name__)


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """
    Enforces SQLite foreign-key constraint validation and cascade/set-null
    behaviors on every newly opened database connection.
    """
    try:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    except Exception:
        # Ignore non-SQLite connections or drivers without PRAGMA support
        pass


# Engine configuration with connection pooling and liveness checks
engine_kwargs = {
    "pool_pre_ping": True,
}

# Apply pool size configurations and connect timeout for client-server databases like PostgreSQL
if not settings.SQLALCHEMY_DATABASE_URI.startswith("sqlite"):
    engine_kwargs.update({
        "pool_size": settings.DB_POOL_SIZE,
        "max_overflow": settings.DB_MAX_OVERFLOW,
        "pool_timeout": settings.DB_POOL_TIMEOUT,
        "pool_recycle": settings.DB_POOL_RECYCLE,
        "connect_args": {"connect_timeout": 5},
    })


def _normalize_uri(raw_uri: str) -> str:
    uri = raw_uri.strip().strip('"').strip("'")
    if uri.startswith("postgres://"):
        uri = uri.replace("postgres://", "postgresql+psycopg2://", 1)
    elif uri.startswith("postgresql://"):
        uri = uri.replace("postgresql://", "postgresql+psycopg2://", 1)
    # Ensure SSL is enabled for remote cloud databases (Supabase, Neon, AWS, Render)
    if not any(loc in uri for loc in ("localhost", "127.0.0.1", "sqlite")) and "sslmode" not in uri:
        sep = "&" if "?" in uri else "?"
        uri = f"{uri}{sep}sslmode=require"
    return uri


def _create_resilient_engine():
    primary_uri = _normalize_uri(settings.SQLALCHEMY_DATABASE_URI)
    
    # 1. If SQLite is configured, initialize it directly
    if primary_uri.startswith("sqlite"):
        from app.core.config import BACKEND_DIR
        abs_db = (BACKEND_DIR / "findnest_local.db").resolve().as_posix()
        return create_engine(f"sqlite:///{abs_db}", connect_args={"check_same_thread": False})

    # 2. First attempt: primary configured PostgreSQL URI
    try:
        eng = create_engine(primary_uri, **engine_kwargs)
        with eng.connect() as conn:
            pass
        logger.info("[Database] Connected successfully using primary connection URI.")
        return eng
    except Exception as exc:
        host_info = primary_uri.split("@")[-1] if "@" in primary_uri else primary_uri
        logger.warning(
            "[Database] Primary connection failed (%s): %s",
            host_info,
            exc,
        )

        # 3. Supabase IPv6 -> IPv4 Pooler Auto-Translation
        if ".supabase.co" in primary_uri:
            try:
                ref_match = re.search(r"@(?:db\.)?([a-z0-9]+)\.supabase\.co(?::\d+)?", primary_uri)
                if ref_match:
                    proj_ref = ref_match.group(1)
                    pooler_uri = re.sub(
                        r"@(?:db\.)?" + proj_ref + r"\.supabase\.co(?::\d+)?",
                        r"@aws-0-ap-northeast-1.pooler.supabase.com:5432",
                        primary_uri
                    )
                    # Adjust username to postgres.<ref> required by Supabase poolers
                    if f"postgres.{proj_ref}" not in pooler_uri:
                        pooler_uri = pooler_uri.replace(
                            "postgres:",
                            f"postgres.{proj_ref}:",
                            1
                        )
                    if "sslmode=require" not in pooler_uri:
                        sep = "&" if "?" in pooler_uri else "?"
                        pooler_uri = f"{pooler_uri}{sep}sslmode=require"

                    logger.info("[Database] Attempting Supabase IPv4 pooler connection (%s)...", pooler_uri.split("@")[-1])
                    eng = create_engine(pooler_uri, **engine_kwargs)
                    with eng.connect() as conn:
                        pass
                    logger.info("[Database] Connected successfully to Supabase via IPv4 pooler!")
                    return eng
            except Exception as pooler_err:
                logger.warning("[Database] Supabase pooler connection failed: %s", pooler_err)

        # 4. Local PostgreSQL fallback (for local development)
        if any(local in primary_uri for local in ("localhost", "127.0.0.1")):
            try:
                local_uri = (
                    f"postgresql+psycopg2://{settings.POSTGRES_USER}:{settings.POSTGRES_PASSWORD}@"
                    f"{settings.POSTGRES_SERVER}:{settings.POSTGRES_PORT}/{settings.POSTGRES_DB}"
                )
                eng = create_engine(local_uri, **engine_kwargs)
                with eng.connect() as conn:
                    pass
                logger.info("[Database] Connected to local PostgreSQL.")
                return eng
            except Exception as local_err:
                logger.warning("[Database] Local fallback failed: %s", local_err)

        # 5. Resilient Fallback: do NOT crash or hang Uvicorn process on startup.
        # If remote or local PostgreSQL is unreachable, immediately fallback to local SQLite findnest_local.db!
        logger.warning(
            "[Database] Could not connect to remote PostgreSQL (%s). "
            "Falling back to persistent local SQLite findnest_local.db for zero-downtime operation.",
            host_info,
        )
        from app.core.config import BACKEND_DIR
        abs_db = (BACKEND_DIR / "findnest_local.db").resolve().as_posix()
        return create_engine(f"sqlite:///{abs_db}", connect_args={"check_same_thread": False})



engine = _create_resilient_engine()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency yielding a database session per request
    and ensuring proper rollback on error and closure upon completion.
    """
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
