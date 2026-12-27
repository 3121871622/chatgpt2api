"""SQLAlchemy models for the per-user image asset library.

``portal_user_assets`` is additive: it is created by ``DatabaseBase.create_all``
and never alters an existing table.  A row only keeps owner-bound metadata and
a canonical same-origin URL (``/images/<rel>``); the master image bytes remain
owned by the shared image storage and are never copied or deleted here.

A partial unique index on ``(user_id, sha256)`` for active rows keeps content
deduplication race-safe while still allowing a soft-deleted asset to be saved
again.  ``portal_user_asset_quotas`` is the extension point for future plans:
a positive ``quota_bytes`` overrides the installation default for that user.
"""
from __future__ import annotations

from sqlalchemy import BigInteger, Column, Index, Integer, String, Text, text

from services.application_database import DatabaseBase


class UserAssetModel(DatabaseBase):
    __tablename__ = "portal_user_assets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(32), nullable=False, index=True)
    call_id = Column(String(128), nullable=False, default="")
    # Canonical same-origin paths: /images/<rel> and /image-thumbnails/<rel>.
    # Storing them relative keeps rows valid when the public base URL changes.
    url = Column(String(1024), nullable=False, default="")
    thumb_url = Column(String(1024), nullable=False, default="")
    kind = Column(String(16), nullable=False, default="image")
    model = Column(String(200), nullable=False, default="")
    prompt = Column(Text, nullable=False, default="")
    source = Column(String(32), nullable=False, default="manual")
    path = Column(String(512), nullable=False, default="")  # relative to images_dir
    # BigInteger: the 2 GiB default quota is bigger than a 32-bit integer.
    bytes = Column(BigInteger, nullable=False, default=0)
    sha256 = Column(String(64), nullable=False, default="")
    width = Column(Integer, nullable=False, default=0)
    height = Column(Integer, nullable=False, default=0)
    created_at = Column(String(40), nullable=False, default="")
    deleted_at = Column(String(40), nullable=False, default="")

    __table_args__ = (
        Index("ix_portal_user_assets_user_created", "user_id", "created_at"),
        Index("ix_portal_user_assets_user_sha", "user_id", "sha256"),
        Index(
            "ux_portal_user_assets_active_sha",
            "user_id",
            "sha256",
            unique=True,
            sqlite_where=text("deleted_at = ''"),
            postgresql_where=text("deleted_at = ''"),
        ),
    )


class UserAssetQuotaModel(DatabaseBase):
    """Per-user asset quota override (future plan / enterprise tiers)."""

    __tablename__ = "portal_user_asset_quotas"

    user_id = Column(String(32), primary_key=True)
    quota_bytes = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(String(40), nullable=False, default="")


__all__ = ["UserAssetModel", "UserAssetQuotaModel"]
