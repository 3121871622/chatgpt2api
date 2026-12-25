"""Regression tests for the application-database SQLite connection pool.

File-backed SQLite used ``NullPool``: every session opened a new DBAPI
connection, ran all four PRAGMAs (including ``journal_mode=WAL``) and closed
the connection at commit.  Measured locally that cost tens of milliseconds per
call-record append, which compounded the synchronous logging problem in
``services/log_service.py``.  These tests pin the pooled behaviour, its
disposal, its thread-safety, the in-memory exception and PostgreSQL's
unchanged pool configuration.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import event, text
from sqlalchemy.pool import NullPool, QueuePool

from services.application_database import (
    _sqlite_url_uses_memory,
    create_database_engine,
    dispose_all_database_engines,
    dispose_database_engine,
)
from services.call_record_service import CallRecordService
from services.storage.call_record_repository import CallRecordRepository

POOL_ENV = (
    "DATABASE_POOL_SIZE",
    "DATABASE_MAX_OVERFLOW",
    "DATABASE_POOL_TIMEOUT_SECONDS",
    "SQLITE_BUSY_TIMEOUT_SECONDS",
)


def _sqlite_url(tmp_path) -> str:
    return f"sqlite:///{(tmp_path / 'pool.db').as_posix()}"


def _clear_pool_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in POOL_ENV:
        monkeypatch.delenv(name, raising=False)


def test_file_sqlite_engine_reuses_a_pooled_connection(tmp_path, monkeypatch) -> None:
    _clear_pool_env(monkeypatch)
    url = _sqlite_url(tmp_path)
    repository = CallRecordRepository(url)
    service = CallRecordService(repository)
    engine = repository.engine
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 10

        # Warm the pool and confirm its per-connection PRAGMA state.
        service.add("call", "warmup", {"status": "success"})
        with engine.connect() as connection:
            assert str(connection.execute(text("PRAGMA journal_mode")).scalar()).lower() == "wal"
            assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert connection.execute(text("PRAGMA busy_timeout")).scalar() == 30000
            assert connection.execute(text("PRAGMA synchronous")).scalar() == 1

        connects = []

        @event.listens_for(engine, "connect")
        def _count_connect(_dbapi_connection, _connection_record) -> None:
            connects.append(1)

        for index in range(10):
            service.add(
                "call",
                f"pooled-{index}",
                {"status": "success", "endpoint": "/v1/images/generations", "model": "image-model"},
            )

        # QueuePool checked out and returned the same connection; nothing was
        # opened or closed per append (NullPool used to open ten connections).
        assert connects == []
        assert engine.pool.checkedin() == 1
        assert engine.pool.checkedout() == 0

        with engine.connect() as connection:
            assert str(connection.execute(text("PRAGMA journal_mode")).scalar()).lower() == "wal"
            assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert connects == []
    finally:
        dispose_database_engine(url)
    assert engine.pool.checkedin() == 0


def test_dispose_database_engine_evicts_the_cache_and_closes_the_pool(tmp_path) -> None:
    url = _sqlite_url(tmp_path)
    first = create_database_engine(url)
    assert create_database_engine(url) is first
    with first.connect() as connection:
        connection.execute(text("SELECT 1"))
    assert first.pool.checkedin() == 1

    dispose_database_engine(url)
    assert first.pool.checkedin() == 0

    second = create_database_engine(url)
    try:
        assert second is not first
        assert create_database_engine(url) is second
    finally:
        dispose_database_engine(url)


def test_dispose_all_database_engines_closes_every_cached_pool(tmp_path) -> None:
    url_a = f"sqlite:///{(tmp_path / 'a.db').as_posix()}"
    url_b = f"sqlite:///{(tmp_path / 'b.db').as_posix()}"
    engine_a = create_database_engine(url_a)
    engine_b = create_database_engine(url_b)
    for engine in (engine_a, engine_b):
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        assert engine.pool.checkedin() == 1

    dispose_all_database_engines()

    assert engine_a.pool.checkedin() == 0
    assert engine_b.pool.checkedin() == 0


@pytest.mark.parametrize(
    "url",
    [
        "sqlite://",
        "sqlite:///:memory:",
        "sqlite:///file::memory:?cache=shared",
        "sqlite:///file:memdb1?mode=memory&cache=shared&uri=true",
    ],
)
def test_in_memory_sqlite_urls_keep_nullpool(url: str) -> None:
    assert _sqlite_url_uses_memory(url) is True
    engine = create_database_engine(url, shared=False)
    try:
        assert isinstance(engine.pool, NullPool)
    finally:
        engine.dispose()


def test_file_sqlite_url_is_not_treated_as_memory(tmp_path) -> None:
    assert _sqlite_url_uses_memory(_sqlite_url(tmp_path)) is False


def test_sqlite_pool_follows_database_pool_settings(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_POOL_SIZE", "4")
    monkeypatch.setenv("DATABASE_MAX_OVERFLOW", "2")
    monkeypatch.setenv("DATABASE_POOL_TIMEOUT_SECONDS", "7")
    engine = create_database_engine(_sqlite_url(tmp_path), shared=False)
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 4
        assert engine.pool._max_overflow == 2
        assert engine.pool.timeout() == 7
    finally:
        engine.dispose()


def test_postgresql_pool_configuration_is_unchanged(monkeypatch) -> None:
    _clear_pool_env(monkeypatch)
    engine = create_database_engine(
        "postgresql+psycopg2://user:pass@localhost:5432/example",
        shared=False,
    )
    try:
        assert engine.dialect.name == "postgresql"
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 10
        assert engine.pool._max_overflow == 20
        assert engine.pool.timeout() == 30
    finally:
        engine.dispose()


def test_pooled_engine_handles_concurrent_append_writers(tmp_path, monkeypatch) -> None:
    _clear_pool_env(monkeypatch)
    url = _sqlite_url(tmp_path)
    repository = CallRecordRepository(url)
    service = CallRecordService(repository)
    try:
        def write(index: int) -> None:
            service.add(
                "call",
                f"concurrent-{index}",
                {
                    "call_id": f"concurrent-{index}",
                    "status": "success",
                    "endpoint": "/v1/chat/completions",
                    "model": "text-model",
                },
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(write, range(24)))

        items = service.list(type="call", limit=100)
        assert len(items) == 24
        assert {item["detail"]["call_id"] for item in items} == {
            f"concurrent-{index}" for index in range(24)
        }
        assert repository.engine.pool.checkedout() == 0
    finally:
        dispose_database_engine(url)
