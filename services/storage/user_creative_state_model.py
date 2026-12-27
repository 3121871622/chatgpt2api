"""SQLAlchemy model for the per-user creative tool state (G08).

``portal_creative_state`` is additive and created by ``DatabaseBase.create_all``.
One row stores one whitelisted namespace for one portal user: the serialized
JSON state plus a monotonically increasing revision used for optimistic
concurrency control.  The value is stored as canonical JSON text so "same
content" saves can be detected without bumping the revision.
"""
from __future__ import annotations

from sqlalchemy import Column, Index, Integer, String, Text

from services.application_database import DatabaseBase


class CreativeStateModel(DatabaseBase):
    __tablename__ = "portal_creative_state"

    user_id = Column(String(32), primary_key=True)
    namespace = Column(String(64), primary_key=True)
    state_json = Column(Text, nullable=False, default="")
    revision = Column(Integer, nullable=False, default=0)
    updated_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")

    __table_args__ = (
        Index("ix_portal_creative_state_user_updated", "user_id", "updated_at"),
    )


__all__ = ["CreativeStateModel"]
