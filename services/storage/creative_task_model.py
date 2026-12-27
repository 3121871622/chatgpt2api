"""Persistent rows for the G07 creative image generation task queue."""
from __future__ import annotations

from sqlalchemy import BigInteger, Column, Index, String, Text

from services.application_database import DatabaseBase


class CreativeTaskModel(DatabaseBase):
    """One user-owned asynchronous creative task.

    ``request_json`` stores the normalized generate request (including the
    resolved ``base_url`` so the worker never needs a FastAPI Request).
    ``result_json`` is empty until success.  ``created_ns`` is an internal
    monotonic ordering key because the displayed timestamps have 1s precision.
    """

    __tablename__ = "portal_creative_tasks"

    id = Column(String(64), primary_key=True)
    user_id = Column(String(64), nullable=False, default="")
    kind = Column(String(40), nullable=False, default="image.generate")
    status = Column(String(16), nullable=False, default="queued")
    request_json = Column(Text, nullable=False, default="{}")
    result_json = Column(Text, nullable=False, default="")
    error = Column(Text, nullable=False, default="")
    error_code = Column(String(64), nullable=False, default="")
    call_id = Column(String(64), nullable=False, default="")
    retry_of = Column(String(64), nullable=True)
    request_key = Column(String(64), nullable=False, default="")
    created_ns = Column(BigInteger, nullable=False, default=0)
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")
    started_at = Column(String(40), nullable=False, default="")
    finished_at = Column(String(40), nullable=False, default="")
    __table_args__ = (
        Index("ix_portal_creative_tasks_owner_created", "user_id", "created_ns"),
        Index("ix_portal_creative_tasks_status", "status"),
        Index("ix_portal_creative_tasks_owner_status", "user_id", "status"),
        Index("ux_portal_creative_tasks_retry_of", "retry_of", unique=True),
    )


__all__ = ["CreativeTaskModel"]
