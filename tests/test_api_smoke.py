from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import create_app

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(scope="module")
def client() -> TestClient:
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def test_version_endpoint(client: TestClient) -> None:
    response = client.get("/version")
    assert response.status_code == 200
    expected = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()
    assert response.json()["version"] == expected


def test_auth_requires_bearer(client: TestClient) -> None:
    assert client.get("/api/system/scheduler").status_code == 401
    wrong = client.get("/api/system/scheduler", headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 401


def test_scheduler_snapshot(client: TestClient) -> None:
    response = client.get("/api/system/scheduler", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    for key in ("enabled", "mode", "level", "scale", "hardware", "load", "base", "effective"):
        assert key in payload
    assert payload["hardware"]["cpu_cores"] >= 1
    assert 0 < payload["scale"] <= 1
    assert "account_processing_concurrency" in payload["base"]


def test_scheduler_mode_switch(client: TestClient) -> None:
    manual = client.post(
        "/api/system/scheduler/mode",
        headers=HEADERS,
        json={"mode": "manual"},
    )
    assert manual.status_code == 200
    assert manual.json()["mode"] == "manual"

    auto = client.post(
        "/api/system/scheduler/mode",
        headers=HEADERS,
        json={"mode": "auto"},
    )
    assert auto.status_code == 200
    assert auto.json()["mode"] == "auto"


def test_scheduler_policy_is_validated(client: TestClient) -> None:
    response = client.post(
        "/api/system/scheduler/policy",
        headers=HEADERS,
        json={
            "enabled": True,
            "mode": "auto",
            "cpu_high": 90,
            "mem_high": 92,
            "cpu_low": 60,
            "mem_low": 70,
            "restore_hold_seconds": 240,
            "sample_interval_seconds": 5,
            "min_scale_percent": 25,
            "hardware_override": "high",
        },
    )
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["watermarks"]["cpu_high"] == 90
    assert snapshot["hardware"]["effective_tier"] == "high"

    bad = client.post(
        "/api/system/scheduler/policy",
        headers=HEADERS,
        json={
            "enabled": True,
            "mode": "auto",
            "cpu_high": 500,
            "mem_high": 92,
            "cpu_low": 60,
            "mem_low": 70,
            "restore_hold_seconds": 240,
            "sample_interval_seconds": 5,
            "min_scale_percent": 25,
            "hardware_override": "auto",
        },
    )
    assert bad.status_code == 422


def test_database_status_and_maintenance(client: TestClient) -> None:
    status = client.get("/api/system/database", headers=HEADERS)
    assert status.status_code == 200
    assert status.json()["backend"] == "sqlite"

    result = client.post(
        "/api/system/database/maintenance",
        headers=HEADERS,
        json={"operations": ["check"]},
    )
    assert result.status_code == 200
    payload = result.json()
    assert payload["ok"] is True
    assert payload["integrity"]["ok"] is True

    unknown = client.post(
        "/api/system/database/maintenance",
        headers=HEADERS,
        json={"operations": ["nope"]},
    )
    assert unknown.status_code == 409


def test_queue_status(client: TestClient) -> None:
    response = client.get("/api/system/queue", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert "stats" in payload and "jobs" in payload
    assert payload["stats"]["workers"] >= 0


def test_proxy_health_status(client: TestClient) -> None:
    response = client.get("/api/system/proxy-health", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert "health" in payload
    assert isinstance(payload["health"]["nodes"], list)


def test_accounts_pagination(client: TestClient) -> None:
    response = client.get("/api/accounts", headers=HEADERS, params={"page": 1, "page_size": 5000})
    assert response.status_code == 200
    payload = response.json()
    assert payload["page"] == 1
    assert payload["page_size"] == 5000

    too_large = client.get("/api/accounts", headers=HEADERS, params={"page_size": 50000})
    assert too_large.status_code == 422


def test_removed_update_endpoints_are_gone(client: TestClient) -> None:
    for path in ("/api/system/update-status", "/api/system/update-task"):
        assert client.get(path, headers=HEADERS).status_code == 404
    # POST only reaches the static catch-all, so it must not be routed at all.
    assert client.post("/api/system/update", headers=HEADERS).status_code in {404, 405}


def test_dashboard_exposes_one_hour_range(client: TestClient) -> None:
    response = client.get("/api/dashboard", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert "1h" in payload["meta"]["available_ranges"]
    assert payload["ranges"]["1h"]["window"]["bucket_count"] == 1
    assert payload["ranges"]["1h"]["window"]["bucket_unit"] == "hour"


def test_spa_deep_links_serve_the_console(client: TestClient) -> None:
    """Hard refresh on a client route must not 404 (history-mode SPA)."""
    index = client.get("/")
    if index.status_code != 200:
        pytest.skip("console assets are not built in this checkout")
    for path in ("/accounts", "/settings", "/dashboard", "/studio"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "<div id=\"app\">" in response.text


def test_unknown_api_path_stays_404(client: TestClient) -> None:
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404


def test_legacy_sync_endpoints(client: TestClient) -> None:
    status = client.get("/api/system/legacy-sync", headers=HEADERS)
    assert status.status_code == 200
    payload = status.json()
    assert "config" in payload and "probes" in payload

    saved = client.post(
        "/api/system/legacy-sync",
        headers=HEADERS,
        json={
            "enabled": False,
            "paths": ["/tmp/does-not-exist"],
            "interval_seconds": 300,
            "sync_settings": "fill",
        },
    )
    assert saved.status_code == 200
    config = saved.json()["config"]
    assert config["interval_seconds"] == 300
    assert config["paths"] == ["/tmp/does-not-exist"]

    dry = client.post(
        "/api/system/legacy-sync/run",
        headers=HEADERS,
        json={"dry_run": True},
    )
    assert dry.status_code == 200
    result = dry.json()["result"]
    assert result["added_accounts"] == 0
    assert result["errors"], "missing path must be reported, not crash"


def test_changelog_endpoint(client: TestClient) -> None:
    response = client.get("/api/system/changelog", headers=HEADERS, params={"limit": 3})
    assert response.status_code == 200
    payload = response.json()
    assert payload["current_version"]
    assert len(payload["releases"]) >= 1
    assert payload["releases"][0]["version"] == payload["current_version"]


def test_credential_summary_and_cleanup_dry_run(client: TestClient) -> None:
    summary = client.get("/api/accounts/credential-summary", headers=HEADERS)
    assert summary.status_code == 200
    payload = summary.json()
    assert payload["total"] >= 0
    assert set(payload["availability"]) == {"usable", "recoverable", "unavailable"}
    assert "cleanup_tokens" not in payload

    dry = client.post(
        "/api/accounts/credential-cleanup",
        headers=HEADERS,
        json={"dry_run": True},
    )
    assert dry.status_code == 200
    body = dry.json()
    assert body["dry_run"] is True
    assert body["candidates"] >= 0


def test_scheduler_policy_patch_is_partial(client: TestClient) -> None:
    original = client.get("/api/system/scheduler", headers=HEADERS).json()["watermarks"]
    patched = client.post(
        "/api/system/scheduler/policy",
        headers=HEADERS,
        json={"cpu_high": 88},
    )
    assert patched.status_code == 200
    watermarks = patched.json()["watermarks"]
    assert watermarks["cpu_high"] == 88.0
    assert watermarks["cpu_low"] == original["cpu_low"]
    assert watermarks["mem_high"] == original["mem_high"]

    invalid = client.post(
        "/api/system/scheduler/policy",
        headers=HEADERS,
        json={"cpu_high": 50, "cpu_low": 60},
    )
    assert invalid.status_code == 400

    restored = client.post(
        "/api/system/scheduler/policy",
        headers=HEADERS,
        json={"cpu_high": original["cpu_high"]},
    )
    assert restored.status_code == 200


def test_load_status_endpoint(client: TestClient) -> None:
    response = client.get("/api/system/load", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert payload["admission"]["limit"] >= 64
    assert payload["admission"]["inflight"] == 0
    assert payload["thread_tokens"] >= 64
    assert "governor" in payload and "queue" in payload


def test_pool_alert_endpoints(client: TestClient) -> None:
    status = client.get("/api/system/pool-alerts", headers=HEADERS)
    assert status.status_code == 200
    assert "config" in status.json()

    saved = client.post(
        "/api/system/pool-alerts",
        headers=HEADERS,
        json={"enabled": False, "min_usable": 2, "min_refresh_ratio_percent": 20},
    )
    assert saved.status_code == 200
    config = saved.json()["config"]
    assert config["min_usable"] == 2
    assert config["min_refresh_ratio_percent"] == 20

    run = client.post(
        "/api/system/pool-alerts/run",
        headers=HEADERS,
        json={"dry_run": True},
    )
    assert run.status_code == 200
    assert "report" in run.json()


def test_account_governance_endpoints(client: TestClient) -> None:
    status = client.get("/api/system/account-governance", headers=HEADERS)
    assert status.status_code == 200
    assert "config" in status.json()

    saved = client.post(
        "/api/system/account-governance",
        headers=HEADERS,
        json={"enabled": False, "mode": "report", "run_every_hours": 24},
    )
    assert saved.status_code == 200
    config = saved.json()["config"]
    assert config["mode"] == "report"
    assert config["run_every_hours"] == 24

    preview = client.post(
        "/api/system/account-governance/run",
        headers=HEADERS,
        json={"dry_run": True, "mode": "purge"},
    )
    assert preview.status_code == 200
    report = preview.json()["report"]
    assert report["effective_mode"] == "purge"
    assert report["dead_accounts"] >= 0


def test_metrics_endpoint(client: TestClient) -> None:
    response = client.get("/metrics", headers=HEADERS)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert "qingmeng_pool_accounts" in body
    assert "qingmeng_queue_active_jobs" in body
    assert "qingmeng_database_size_bytes" in body

    anonymous = client.get("/metrics")
    assert anonymous.status_code == 401


def test_local_backup_and_audit_endpoints(client: TestClient) -> None:
    status = client.get("/api/system/local-backup", headers=HEADERS)
    assert status.status_code == 200
    assert "config" in status.json()

    saved = client.post(
        "/api/system/local-backup",
        headers=HEADERS,
        json={"enabled": False, "interval_hours": 24, "keep": 3},
    )
    assert saved.status_code == 200
    assert saved.json()["config"]["keep"] == 3

    run = client.post("/api/system/local-backup/run", headers=HEADERS)
    assert run.status_code == 200
    assert "report" in run.json()

    audit = client.get("/api/system/audit", headers=HEADERS, params={"limit": 10})
    assert audit.status_code == 200
    entries = audit.json()
    assert isinstance(entries, list)
    assert any(entry.get("action") == "backup.run" for entry in entries)


def test_legacy_import_upload_and_import(client: TestClient, tmp_path) -> None:
    import io
    import json as _json
    import sqlite3

    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    try:
        conn.execute("create table accounts (access_token text primary key, data text)")
        conn.execute(
            "insert into accounts (access_token, data) values (?, ?)",
            ("tok-a", _json.dumps({"management_id": "id-a", "email": "a@x.com", "status": "正常"})),
        )
        conn.execute("create table system_settings (id integer primary key, data text)")
        conn.execute("insert into system_settings (data) values (?)", (_json.dumps({"base_url": "https://legacy"}),))
        conn.commit()
    finally:
        conn.close()

    with path.open("rb") as handle:
        upload = client.post(
            "/api/system/legacy-sync/upload",
            headers=HEADERS,
            files={"file": ("chatgpt2api.db", handle, "application/octet-stream")},
        )
    assert upload.status_code == 200
    summary = upload.json()
    assert summary["accounts"] == 1
    import_id = summary["import_id"]

    preview = client.get(
        f"/api/system/legacy-sync/imports/{import_id}/accounts",
        headers=HEADERS,
    )
    assert preview.status_code == 200
    assert preview.json()["total"] == 1

    unconfirmed = client.post(
        f"/api/system/legacy-sync/imports/{import_id}/import",
        headers=HEADERS,
        json={"options": {"accounts": {"enabled": True, "mode": "all"}}, "dry_run": False},
    )
    assert unconfirmed.status_code == 400
    assert unconfirmed.json()["detail"]["error"]["code"] == "confirmation_required"

    dry = client.post(
        f"/api/system/legacy-sync/imports/{import_id}/import",
        headers=HEADERS,
        json={"options": {"accounts": {"enabled": True, "mode": "all"}}, "dry_run": True},
    )
    assert dry.status_code == 200
    assert dry.json()["result"]["accounts_added"] == 1

    real = client.post(
        f"/api/system/legacy-sync/imports/{import_id}/import",
        headers=HEADERS,
        json={
            "options": {"accounts": {"enabled": True, "mode": "all"}},
            "dry_run": False,
            "confirm": True,
        },
    )
    assert real.status_code == 200
    assert real.json()["result"]["accounts_added"] == 1

    deleted = client.delete(f"/api/system/legacy-sync/imports/{import_id}", headers=HEADERS)
    assert deleted.status_code == 200
    assert client.get("/api/system/legacy-sync/imports", headers=HEADERS).json()["items"] == []


def test_credential_cleanup_requires_confirmation(client: TestClient) -> None:
    refused = client.post(
        "/api/accounts/credential-cleanup",
        headers=HEADERS,
        json={"dry_run": False},
    )
    assert refused.status_code == 400
    assert refused.json()["detail"]["error"]["code"] == "confirmation_required"


def test_debug_log_endpoints(client: TestClient) -> None:
    status = client.get("/api/system/debug-logs", headers=HEADERS)
    assert status.status_code == 200
    payload = status.json()
    assert "config" in payload and "total_bytes" in payload

    saved = client.post(
        "/api/system/debug-logs",
        headers=HEADERS,
        json={"enabled": False, "mode": "size", "max_size_mb": 512, "slack_mb": 100},
    )
    assert saved.status_code == 200
    config = saved.json()["config"]
    assert config["mode"] == "size"
    assert config["max_size_mb"] == 512
    assert config["slack_mb"] == 100

    export = client.post("/api/system/debug-logs/export", headers=HEADERS)
    assert export.status_code == 200
    assert export.content[:2] == b"PK"

    cleared = client.post(
        "/api/system/debug-logs/clear",
        headers=HEADERS,
        json={"confirm": True},
    )
    assert cleared.status_code == 200
    assert cleared.json()["file_count"] == 0

    refused = client.post("/api/system/debug-logs/clear", headers=HEADERS, json={})
    assert refused.status_code == 400
    assert refused.json()["detail"]["error"]["code"] == "confirmation_required"
