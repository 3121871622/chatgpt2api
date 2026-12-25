from __future__ import annotations

from typing import Any

from services.model_catalog_service import get_model_catalog


def _model_item(model: str) -> dict[str, Any]:
    return {
        "id": model,
        "object": "model",
        "created": 0,
        "owned_by": "chatgpt2api",
        "permission": [],
        "root": model,
        "parent": None,
    }


def list_models(identity: dict[str, Any] | None = None) -> dict[str, Any]:
    catalog = get_model_catalog()
    models = list(catalog.all_models)
    if isinstance(identity, dict) and str(identity.get("role") or "") != "admin":
        owner = str(identity.get("owner_user_id") or "").strip()
        if owner:
            # Owner-bound user keys see only models that are currently listed
            # for their group and this key.  Admin / legacy unowned keys keep
            # the full historical catalog regardless of user-side switches.
            try:
                from services.user_billing_service import user_billing_service

                available = {
                    str(item.get("model") or "")
                    for item in user_billing_service.pricing_for_user(owner)
                    if item.get("enabled") is not False
                    and user_billing_service.model_allowed(owner, str(item.get("model") or ""))
                }
                limits = identity.get("model_limits") or []
                if limits:
                    available &= {str(item) for item in limits}
                models = [model for model in models if model in available]
            except Exception:
                pass
    return {"object": "list", "data": [_model_item(model) for model in models]}
