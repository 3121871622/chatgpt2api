"""Shared SQLAlchemy models for the user portal, wallet and billing domain.

Kept in one module so every service and startup path imports the same
metadata before ``initialize_application_database`` runs.  Timestamps are
stored as Asia/Shanghai ISO strings, matching the existing call-record and
auth-key tables.
"""
from __future__ import annotations

from sqlalchemy import Boolean, Column, Integer, String, Text, UniqueConstraint, Index

from services.application_database import DatabaseBase


class UserGroupModel(DatabaseBase):
    __tablename__ = "portal_user_groups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(64), nullable=False, unique=True)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=False, default="")
    multiplier_bp = Column(Integer, nullable=False, default=10000)
    allowed_models = Column(Text, nullable=False, default="")  # comma-separated, empty = all
    enabled = Column(Boolean, nullable=False, default=True)
    is_default = Column(Boolean, nullable=False, default=False)
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserAccountModel(DatabaseBase):
    __tablename__ = "portal_users"

    id = Column(String(32), primary_key=True)
    email = Column(String(320), nullable=False, unique=True)
    display_name = Column(String(120), nullable=False, default="")
    password_hash = Column(String(512), nullable=False, default="")
    group_id = Column(Integer, nullable=True)
    status = Column(String(16), nullable=False, default="active")
    email_verified_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")
    last_login_at = Column(String(40), nullable=False, default="")


class UserSessionModel(DatabaseBase):
    __tablename__ = "portal_user_sessions"

    id = Column(String(64), primary_key=True)  # sha256(raw cookie token)
    user_id = Column(String(32), nullable=False, index=True)
    csrf_token = Column(String(128), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    expires_at = Column(String(40), nullable=False, default="")
    revoked_at = Column(String(40), nullable=False, default="")
    last_seen_at = Column(String(40), nullable=False, default="")


class UserSecurityModel(DatabaseBase):
    __tablename__ = "portal_user_security"

    user_id = Column(String(32), primary_key=True)
    secondary_password_hash = Column(String(512), nullable=False, default="")
    failed_attempts = Column(Integer, nullable=False, default=0)
    locked_until = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserSecurityTokenModel(DatabaseBase):
    __tablename__ = "portal_user_security_tokens"

    token_hash = Column(String(64), primary_key=True)
    user_id = Column(String(32), nullable=False, index=True)
    purpose = Column(String(32), nullable=False, default="sensitive")
    expires_at = Column(String(40), nullable=False, default="")
    used_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")


class UserPasskeyModel(DatabaseBase):
    __tablename__ = "portal_user_passkeys"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(32), nullable=False, index=True)
    credential_id = Column(String(512), nullable=False, unique=True)
    public_key = Column(Text, nullable=False, default="")
    sign_count = Column(Integer, nullable=False, default=0)
    label = Column(String(120), nullable=False, default="通行密钥")
    transports = Column(String(200), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    last_used_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserPasskeyChallengeModel(DatabaseBase):
    __tablename__ = "portal_user_passkey_challenges"

    token_hash = Column(String(64), primary_key=True)
    user_id = Column(String(32), nullable=False, index=True)
    challenge = Column(String(160), nullable=False, default="")
    purpose = Column(String(16), nullable=False, default="")
    rp_id = Column(String(255), nullable=False, default="")
    origin = Column(String(255), nullable=False, default="")
    expires_at = Column(String(40), nullable=False, default="")
    used_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")


class UserTwoFactorModel(DatabaseBase):
    __tablename__ = "portal_user_two_factor"

    user_id = Column(String(32), primary_key=True)
    secret = Column(String(80), nullable=False, default="")
    enabled = Column(Boolean, nullable=False, default=False)
    confirmed_at = Column(String(40), nullable=False, default="")
    last_counter = Column(Integer, nullable=False, default=0)
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserEmailCodeModel(DatabaseBase):
    __tablename__ = "portal_user_email_codes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(320), nullable=False, index=True)
    purpose = Column(String(32), nullable=False, default="verify")
    code_hash = Column(String(64), nullable=False, default="")
    expires_at = Column(String(40), nullable=False, default="")
    used_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")


class UserModelPriceModel(DatabaseBase):
    __tablename__ = "portal_model_prices"

    model = Column(String(200), primary_key=True)
    unit = Column(String(24), nullable=False, default="token")
    price_cents = Column(Integer, nullable=False, default=10)
    enabled = Column(Boolean, nullable=False, default=True)
    note = Column(String(240), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserGroupSpecialRateModel(DatabaseBase):
    __tablename__ = "portal_user_group_special_rates"
    __table_args__ = (
        UniqueConstraint("group_id", "model", name="uq_portal_user_group_special_rate"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(Integer, nullable=False, index=True)
    model = Column(String(200), nullable=False)
    multiplier_bp = Column(Integer, nullable=False, default=10000)
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserRateOverrideModel(DatabaseBase):
    __tablename__ = "portal_user_rate_overrides"

    user_id = Column(String(32), primary_key=True)
    multiplier_bp = Column(Integer, nullable=False, default=10000)
    updated_at = Column(String(40), nullable=False, default="")


class UserGroupTopupRateModel(DatabaseBase):
    __tablename__ = "portal_user_group_topup_rates"

    group_id = Column(Integer, primary_key=True, autoincrement=False)
    multiplier_bp = Column(Integer, nullable=False, default=10000)
    updated_at = Column(String(40), nullable=False, default="")


class UserRedemptionModel(DatabaseBase):
    __tablename__ = "portal_redemption_codes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(64), nullable=False, unique=True, index=True)
    name = Column(String(120), nullable=False, default="")
    amount_cents = Column(Integer, nullable=False, default=0)
    enabled = Column(Boolean, nullable=False, default=True)
    used_by_user_id = Column(String(32), nullable=False, default="")
    used_at = Column(String(40), nullable=False, default="")
    expires_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserAnnouncementModel(DatabaseBase):
    __tablename__ = "portal_announcements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False, default="")
    body = Column(Text, nullable=False, default="")
    tone = Column(String(16), nullable=False, default="info")
    enabled = Column(Boolean, nullable=False, default=True)
    pinned = Column(Boolean, nullable=False, default=False)
    starts_at = Column(String(40), nullable=False, default="")
    expires_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserAuditLogModel(DatabaseBase):
    __tablename__ = "portal_audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    actor_id = Column(String(64), nullable=False, default="", index=True)
    actor_label = Column(String(160), nullable=False, default="")
    action = Column(String(80), nullable=False, default="", index=True)
    target_type = Column(String(64), nullable=False, default="")
    target_id = Column(String(160), nullable=False, default="")
    summary = Column(String(500), nullable=False, default="")
    detail = Column(Text, nullable=False, default="")
    ip = Column(String(80), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="", index=True)


class ModelProfileModel(DatabaseBase):
    __tablename__ = "portal_model_profiles"

    model = Column(String(200), primary_key=True)
    display_name = Column(String(200), nullable=False, default="")
    vendor = Column(String(120), nullable=False, default="")
    description = Column(Text, nullable=False, default="")
    tags_json = Column(Text, nullable=False, default="[]")
    endpoint_types_json = Column(Text, nullable=False, default="[]")
    context_length = Column(String(120), nullable=False, default="")
    kind = Column(String(32), nullable=False, default="chat")
    request_example = Column(Text, nullable=False, default="")
    request_example_endpoint = Column(String(120), nullable=False, default="")
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class ModelProfileParametersModel(DatabaseBase):
    __tablename__ = "portal_model_profile_parameters"

    model = Column(String(200), primary_key=True)
    parameters_text = Column(Text, nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class ModelCapabilitiesModel(DatabaseBase):
    """Structured capability metadata for one model (G12).

    Kept separately from portal_model_profiles so adding the feature never
    needs an ALTER on an existing table; create_all adds the new table.
    """

    __tablename__ = "portal_model_capabilities"

    model = Column(String(200), primary_key=True)
    size_options_json = Column(Text, nullable=False, default="[]")
    max_n = Column(Integer, nullable=False, default=4)
    supports_mask = Column(Boolean, nullable=False, default=True)
    supports_stream = Column(Boolean, nullable=False, default=False)
    output_formats_json = Column(Text, nullable=False, default='["png"]')
    updated_at = Column(String(40), nullable=False, default="")


class ModelPromotionModel(DatabaseBase):
    __tablename__ = "portal_model_promotions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False, default="")
    description = Column(Text, nullable=False, default="")
    scope_type = Column(String(16), nullable=False, default="model")
    model = Column(String(200), nullable=False, default="")
    group_id = Column(Integer, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True)
    starts_at = Column(String(40), nullable=False, default="")
    ends_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class ModelChannelModel(DatabaseBase):
    __tablename__ = "portal_model_channels"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False, default="")
    protocol = Column(String(40), nullable=False, default="openai")
    capabilities = Column(String(120), nullable=False, default="")
    base_url = Column(String(500), nullable=False, default="")
    api_key_sealed = Column(Text, nullable=False, default="")
    models_json = Column(Text, nullable=False, default="[]")
    priority = Column(Integer, nullable=False, default=100)
    weight = Column(Integer, nullable=False, default=1)
    concurrency_limit = Column(Integer, nullable=False, default=0)
    timeout_seconds = Column(Integer, nullable=False, default=120)
    enabled = Column(Boolean, nullable=False, default=True)
    remark = Column(Text, nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class ModelChannelGroupModel(DatabaseBase):
    __tablename__ = "portal_model_channel_groups"
    __table_args__ = (
        UniqueConstraint("channel_id", "group_code", name="uq_portal_model_channel_group"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    channel_id = Column(Integer, nullable=False, index=True)
    group_code = Column(String(64), nullable=False, default="default")
    created_at = Column(String(40), nullable=False, default="")


class UserWalletModel(DatabaseBase):
    __tablename__ = "portal_user_wallets"

    user_id = Column(String(32), primary_key=True)
    balance_cents = Column(Integer, nullable=False, default=0)
    held_cents = Column(Integer, nullable=False, default=0)
    updated_at = Column(String(40), nullable=False, default="")


class UserWalletLedgerModel(DatabaseBase):
    __tablename__ = "portal_user_wallet_ledger"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(32), nullable=False, index=True)
    kind = Column(String(24), nullable=False)  # topup/adjust/consume/refund/grant/subscription
    amount_cents = Column(Integer, nullable=False, default=0)
    balance_after_cents = Column(Integer, nullable=False, default=0)
    idempotency_key = Column(String(200), nullable=False, unique=True)
    description = Column(String(500), nullable=False, default="")
    ref_type = Column(String(32), nullable=False, default="")
    ref_id = Column(String(128), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")


class UserKeyQuotaUsageModel(DatabaseBase):
    __tablename__ = "portal_user_key_quota_usage"

    key_id = Column(String(64), primary_key=True)
    user_id = Column(String(32), nullable=False, default="", index=True)
    spent_cents = Column(Integer, nullable=False, default=0)
    updated_at = Column(String(40), nullable=False, default="")


class UserPlanModel(DatabaseBase):
    __tablename__ = "portal_user_plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(64), nullable=False, unique=True)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=False, default="")
    price_cents = Column(Integer, nullable=False, default=0)
    duration_days = Column(Integer, nullable=False, default=30)
    discount_bp = Column(Integer, nullable=False, default=10000)
    included_cents = Column(Integer, nullable=False, default=0)
    enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserSubscriptionModel(DatabaseBase):
    __tablename__ = "portal_user_subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(32), nullable=False, index=True)
    plan_id = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False, default="active")
    started_at = Column(String(40), nullable=False, default="")
    expires_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserRechargeOrderModel(DatabaseBase):
    __tablename__ = "portal_user_recharge_orders"

    id = Column(String(32), primary_key=True)
    user_id = Column(String(32), nullable=False, index=True)
    kind = Column(String(16), nullable=False, default="topup")  # topup/plan
    plan_id = Column(Integer, nullable=True)
    amount_cents = Column(Integer, nullable=False, default=0)
    status = Column(String(16), nullable=False, default="pending")
    provider = Column(String(24), nullable=False, default="")
    provider_order = Column(String(128), nullable=False, default="")
    provider_trade_no = Column(String(128), nullable=False, default="")
    pay_url = Column(Text, nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")
    paid_at = Column(String(40), nullable=False, default="")
    expires_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserPaymentEventModel(DatabaseBase):
    __tablename__ = "portal_user_payment_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String(24), nullable=False, default="")
    event_key = Column(String(200), nullable=False, unique=True)
    payload = Column(Text, nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")


class UserBillingRecordModel(DatabaseBase):
    __tablename__ = "portal_user_billing_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(32), nullable=False, index=True)
    call_id = Column(String(128), nullable=False, unique=True)
    endpoint = Column(String(200), nullable=False, default="")
    model = Column(String(200), nullable=False, default="")
    unit = Column(String(24), nullable=False, default="")
    quantity = Column(Integer, nullable=False, default=0)
    unit_price_cents = Column(Integer, nullable=False, default=0)
    amount_cents = Column(Integer, nullable=False, default=0)
    status = Column(String(24), nullable=False, default="charged")
    description = Column(String(500), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")


class ModelVendorModel(DatabaseBase):
    """Admin-managed public model vendor metadata (1.9.100).

    The existing ``ModelProfileModel.vendor`` string remains the assignment
    key; this table supplies the display name, local icon key, brand colour
    and ordering shown in the user model plaza.
    """

    __tablename__ = "portal_model_vendors"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False, unique=True)
    slug = Column(String(64), nullable=False, unique=True)
    icon = Column(String(64), nullable=False, default="")
    color = Column(String(16), nullable=False, default="")
    description = Column(Text, nullable=False, default="")
    enabled = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class UserReferralCodeModel(DatabaseBase):
    __tablename__ = "portal_user_referral_codes"

    user_id = Column(String(32), primary_key=True)
    code = Column(String(24), nullable=False, unique=True, index=True)
    created_at = Column(String(40), nullable=False, default="")


class UserReferralModel(DatabaseBase):
    __tablename__ = "portal_user_referrals"
    __table_args__ = (
        UniqueConstraint("invitee_user_id", name="uq_portal_user_referral_invitee"),
        Index("ix_portal_user_referrals_inviter", "inviter_user_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    inviter_user_id = Column(String(32), nullable=False)
    invitee_user_id = Column(String(32), nullable=False)
    invite_code = Column(String(24), nullable=False, default="")
    status = Column(String(24), nullable=False, default="registered")  # registered / rewarded / pending
    reward_inviter_cents = Column(Integer, nullable=False, default=0)
    reward_invitee_cents = Column(Integer, nullable=False, default=0)
    created_at = Column(String(40), nullable=False, default="")
    rewarded_at = Column(String(40), nullable=False, default="")


class WorkshopItemModel(DatabaseBase):
    """Curated prompt + result showcase item for the user creative workshop."""

    __tablename__ = "portal_workshop_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    prompt_item_id = Column(String(160), nullable=False, default="", index=True)
    prompt_revision = Column(String(80), nullable=False, default="")
    source_id = Column(String(80), nullable=False, default="")
    source_name = Column(String(120), nullable=False, default="")
    title = Column(String(200), nullable=False, default="")
    type = Column(String(16), nullable=False, default="image")  # image / video
    prompt = Column(Text, nullable=False, default="")
    description = Column(Text, nullable=False, default="")
    cover_url = Column(Text, nullable=False, default="")
    reference_image_urls_json = Column(Text, nullable=False, default="[]")
    author = Column(String(120), nullable=False, default="")
    tags_json = Column(Text, nullable=False, default="[]")
    category = Column(String(120), nullable=False, default="")
    model = Column(String(200), nullable=False, default="")
    size = Column(String(64), nullable=False, default="")
    params_json = Column(Text, nullable=False, default="{}")
    credit_url = Column(Text, nullable=False, default="")
    status = Column(String(16), nullable=False, default="draft")  # draft / published / hidden
    sort_weight = Column(Integer, nullable=False, default=0)
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")
    published_at = Column(String(40), nullable=False, default="")


__all__ = [
    "UserGroupModel",
    "UserAccountModel",
    "UserSessionModel",
    "UserSecurityModel",
    "UserSecurityTokenModel",
    "UserTwoFactorModel",
    "UserPasskeyModel",
    "UserPasskeyChallengeModel",
    "UserEmailCodeModel",
    "UserModelPriceModel",
    "UserGroupSpecialRateModel",
    "UserRateOverrideModel",
    "UserGroupTopupRateModel",
    "UserRedemptionModel",
    "UserAnnouncementModel",
    "UserAuditLogModel",
    "ModelProfileModel",
    "ModelProfileParametersModel",
    "ModelCapabilitiesModel",
    "ModelPromotionModel",
    "ModelChannelModel",
    "UserWalletModel",
    "UserWalletLedgerModel",
    "UserKeyQuotaUsageModel",
    "UserPlanModel",
    "UserSubscriptionModel",
    "UserRechargeOrderModel",
    "UserPaymentEventModel",
    "UserBillingRecordModel",
    "ModelVendorModel",
    "UserReferralCodeModel",
    "UserReferralModel",
    "WorkshopItemModel",
]
