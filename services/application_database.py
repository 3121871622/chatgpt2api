from __future__ import annotations

import os
import threading
from pathlib import Path

from sqlalchemy import create_engine, event, make_url
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base
from sqlalchemy.pool import NullPool, QueuePool


ROOT_DIR = Path(__file__).resolve().parents[1]


def _default_data_dir() -> Path:
    configured = (
        os.getenv("QINGMENG_DATA_DIR")
        or os.getenv("DATA_DIR")
        or ""
    ).strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return ROOT_DIR / "data"


DEFAULT_DATA_DIR = _default_data_dir()
DatabaseBase = declarative_base()

_engines: dict[str, Engine] = {}
_engines_lock = threading.Lock()
_schema_lock = threading.Lock()


def resolve_database_url(data_dir: Path = DEFAULT_DATA_DIR) -> str:
    configured = os.getenv("DATABASE_URL", "").strip()
    if configured:
        if configured.startswith("postgres://"):
            return "postgresql+psycopg2://" + configured.removeprefix("postgres://")
        if configured.startswith("postgresql://"):
            return "postgresql+psycopg2://" + configured.removeprefix("postgresql://")
        return configured

    database_path = (data_dir / "chatgpt2api.db").resolve()
    # Create the directory eagerly: the repository singletons initialise at
    # import time, before ConfigStore would otherwise prepare the data dir.
    database_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{database_path.as_posix()}"


def database_backend_name(database_url: str) -> str:
    return make_url(database_url).get_backend_name()


def is_postgresql_url(database_url: str) -> bool:
    return database_backend_name(database_url) == "postgresql"


def display_database_url(database_url: str) -> str:
    try:
        return make_url(database_url).render_as_string(hide_password=True)
    except Exception:
        return "invalid-database-url"


def _database_cache_key(database_url: str) -> str:
    return make_url(database_url).render_as_string(hide_password=False)


def create_database_engine(database_url: str, *, shared: bool = True) -> Engine:
    cache_key = _database_cache_key(database_url)
    if not shared:
        return _build_database_engine(database_url)
    with _engines_lock:
        engine = _engines.get(cache_key)
        if engine is None:
            engine = _build_database_engine(database_url)
            _engines[cache_key] = engine
        return engine


def dispose_database_engine(database_url: str) -> None:
    """Remove one shared engine from the cache and close its connection pool."""
    cache_key = _database_cache_key(database_url)
    with _engines_lock:
        engine = _engines.pop(cache_key, None)
    if engine is not None:
        engine.dispose()


def dispose_all_database_engines() -> None:
    """Close every shared engine. Intended for process shutdown and test cleanup."""
    with _engines_lock:
        engines = tuple(_engines.values())
        _engines.clear()
    for engine in engines:
        engine.dispose()


def initialize_application_database(database_url: str) -> Engine:
    """Create the current application schema."""
    engine = create_database_engine(database_url)
    with _schema_lock:
        DatabaseBase.metadata.create_all(engine)
    return engine


def _positive_float(name: str, default: float) -> float:
    try:
        return max(1.0, float(os.getenv(name, str(default)) or default))
    except (TypeError, ValueError):
        return default


def _nonnegative_int(name: str, default: int, *, minimum: int = 0) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default)) or default))
    except (TypeError, ValueError):
        return default


def _sqlite_url_uses_memory(database_url: str) -> bool:
    """True for in-memory SQLite URLs, whose database lives per connection."""
    url = make_url(database_url)
    database = str(url.database or "").strip().lower()
    if database in {"", ":memory:"} or database.startswith("file::memory:"):
        return True
    if "mode=memory" in database:
        return True
    mode = url.query.get("mode")
    if isinstance(mode, (list, tuple)):
        mode = mode[0] if mode else ""
    return str(mode or "").strip().lower() == "memory"


def _pool_options() -> dict[str, int]:
    """Sizing shared by PostgreSQL and file-backed SQLite engines."""
    return {
        "pool_size": _nonnegative_int("DATABASE_POOL_SIZE", 10, minimum=1),
        "max_overflow": _nonnegative_int("DATABASE_MAX_OVERFLOW", 20),
        "pool_timeout": _nonnegative_int(
            "DATABASE_POOL_TIMEOUT_SECONDS",
            30,
            minimum=1,
        ),
    }


def _build_database_engine(database_url: str) -> Engine:
    backend = database_backend_name(database_url)
    if backend not in {"sqlite", "postgresql"}:
        raise ValueError(
            f"unsupported application database backend: {backend or 'unknown'}"
        )
    kwargs: dict[str, object] = {
        "pool_pre_ping": True,
        "pool_recycle": 3600,
    }
    if backend == "sqlite":
        timeout_seconds = _positive_float("SQLITE_BUSY_TIMEOUT_SECONDS", 30.0)
        kwargs["connect_args"] = {"timeout": timeout_seconds}
        if _sqlite_url_uses_memory(database_url):
            # An in-memory database is scoped to its connection, so it must
            # never be handed to another thread/connection from a pool.
            kwargs["poolclass"] = NullPool
        else:
            # File-backed SQLite: reuse pooled connections.  With NullPool
            # every repository call opened a new DBAPI connection, ran all
            # four PRAGMAs (including journal_mode=WAL) and tore the
            # connection down at commit -- measured at tens of milliseconds
            # per appended call record on Windows.  A pooled connection runs
            # the connect hook once.  SQLAlchemy sets check_same_thread=False
            # for file databases, so a returned connection may move between
            # worker threads; sessions return it clean after commit/rollback.
            # Sizing follows DATABASE_POOL_SIZE / DATABASE_MAX_OVERFLOW /
            # DATABASE_POOL_TIMEOUT_SECONDS, like PostgreSQL.
            kwargs["poolclass"] = QueuePool
            kwargs.update(_pool_options())
    else:
        kwargs.update(_pool_options())

    engine = create_engine(database_url, **kwargs)
    if backend == "sqlite":
        busy_timeout_ms = int(
            _positive_float("SQLITE_BUSY_TIMEOUT_SECONDS", 30.0) * 1000
        )

        @event.listens_for(engine, "connect")
        def _configure_sqlite(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
            finally:
                cursor.close()

    return engine
