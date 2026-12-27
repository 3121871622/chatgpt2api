"""User asset library: owner isolation, validation, quota and ZIP export."""
from __future__ import annotations

import hashlib
import io
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import api.user_assets as assets_api
import services.user_asset_service as asset_service_module
import services.user_portal_service as portal_module
from services.storage.user_asset_models import UserAssetModel, UserAssetQuotaModel
from services.user_asset_service import (
    AssetExportLimitError,
    AssetNotFoundError,
    AssetTooLargeError,
    AssetUnsupportedTypeError,
    AssetValidationError,
    DEFAULT_QUOTA_BYTES,
    UserAssetService,
)
from services.user_portal_service import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    UserPortalService,
)


def _image_bytes(fmt: str = "PNG", size: tuple[int, int] = (12, 9), color: tuple[int, int, int] = (200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


def _write(images_dir, rel: str, payload: bytes) -> str:
    target = images_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return f"/images/{rel}"


@pytest.fixture
def env(tmp_path, monkeypatch):
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    db_url = f"sqlite:///{(tmp_path / 'assets.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=db_url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    service = UserAssetService(db_url, images_dir=images_dir)
    monkeypatch.setattr(assets_api, "user_asset_service", service)
    app = FastAPI()
    app.include_router(assets_api.create_router())
    return SimpleNamespace(
        tmp_path=tmp_path,
        images_dir=images_dir,
        db_url=db_url,
        portal=portal,
        service=service,
        app=app,
    )


def _session(env, email: str):
    user, pending = env.portal.register_user(email, "secret-123")
    assert not pending
    token, csrf_token, _ttl = env.portal.create_session(user["id"])
    client = TestClient(env.app)
    client.cookies.set(SESSION_COOKIE_NAME, token)
    return user, client, {CSRF_HEADER_NAME: csrf_token}


def _post_asset(client, headers, **payload):
    return client.post("/api/user/assets", json=payload, headers=headers)


# --------------------------------------------------------------------------- auth


def test_asset_api_requires_cookie_and_csrf(env):
    anonymous = TestClient(env.app)
    assert anonymous.get("/api/user/assets").status_code == 401
    assert anonymous.post("/api/user/assets", json={"url": "/images/x.png"}).status_code == 401
    assert anonymous.delete("/api/user/assets/1").status_code == 401
    assert anonymous.post("/api/user/assets/export", json={"ids": [1]}).status_code == 401
    # Admin bearer keys and portal cookies are independent credentials.
    assert anonymous.get(
        "/api/user/assets", headers={"Authorization": "Bearer test-auth-key"}
    ).status_code == 401

    _user, client, headers = _session(env, "csrf@example.test")
    assert client.get("/api/user/assets").status_code == 200
    # Cookie alone is not enough for mutations.
    assert client.post("/api/user/assets", json={"url": "/images/x.png"}).status_code == 403
    assert client.delete("/api/user/assets/1").status_code == 403
    assert client.post("/api/user/assets/export", json={"ids": [1]}).status_code == 403
    # Wrong CSRF value is rejected too.
    assert client.post(
        "/api/user/assets",
        json={"url": "/images/x.png"},
        headers={CSRF_HEADER_NAME: "definitely-wrong"},
    ).status_code == 403
    # Invalid/expired session cookie -> 401.
    client.cookies.set(SESSION_COOKIE_NAME, "bogus-token")
    assert client.get("/api/user/assets").status_code == 401


# ---------------------------------------------------------- add / list / dedupe


def test_add_list_dedupe_and_item_shape(env):
    user, client, headers = _session(env, "owner@example.test")
    payload = _image_bytes(size=(17, 13))
    url_a = _write(env.images_dir, "2026/12/27/a.png", payload)

    created = _post_asset(
        client,
        headers,
        url=url_a,
        model="gpt-image-2",
        prompt="一只猫\n坐在窗边",
        source="manual",
        call_id="call-1",
    )
    assert created.status_code == 200, created.text
    asset = created.json()
    assert asset["duplicate"] is False
    assert asset["id"] > 0
    assert asset["url"] == url_a
    assert asset["path"] == "2026/12/27/a.png"
    assert asset["thumb_url"] == "/image-thumbnails/2026/12/27/a.png"
    assert asset["bytes"] == len(payload)
    assert asset["sha256"] == hashlib.sha256(payload).hexdigest()
    assert (asset["width"], asset["height"]) == (17, 13)
    assert asset["model"] == "gpt-image-2"
    assert asset["prompt"] == "一只猫\n坐在窗边"
    assert asset["source"] == "manual"
    assert asset["call_id"] == "call-1"
    assert asset["created_at"]
    assert "user_id" not in asset
    assert asset["quota"]["used_bytes"] == len(payload)
    assert asset["quota"]["asset_count"] == 1

    # Same URL again -> same row, duplicate flag, no quota change.
    again = _post_asset(client, headers, url=url_a)
    assert again.status_code == 200
    assert again.json()["id"] == asset["id"]
    assert again.json()["duplicate"] is True
    assert again.json()["quota"]["used_bytes"] == len(payload)

    # Different URL, identical bytes -> sha256 dedupe for the same owner.
    url_copy = _write(env.images_dir, "copies/a-copy.png", payload)
    copy = _post_asset(client, headers, url=url_copy)
    assert copy.status_code == 200
    assert copy.json()["id"] == asset["id"]
    assert copy.json()["duplicate"] is True

    # Different image -> a second row; newest first.
    second_payload = _image_bytes(color=(10, 200, 30))
    url_b = _write(env.images_dir, "b.png", second_payload)
    second = _post_asset(client, headers, url=url_b)
    assert second.status_code == 200
    assert second.json()["duplicate"] is False
    assert second.json()["id"] != asset["id"]

    page = client.get("/api/user/assets").json()
    assert page["total"] == 2
    assert page["limit"] == 24
    assert page["offset"] == 0
    assert [item["id"] for item in page["items"]] == [second.json()["id"], asset["id"]]
    assert page["quota"]["used_bytes"] == len(payload) + len(second_payload)
    assert page["quota"]["asset_count"] == 2
    assert page["quota"]["limit_bytes"] == DEFAULT_QUOTA_BYTES
    assert page["quota"]["remaining_bytes"] == DEFAULT_QUOTA_BYTES - page["quota"]["used_bytes"]
    for key in (
        "id", "call_id", "url", "thumb_url", "kind", "model", "prompt", "source",
        "path", "bytes", "sha256", "width", "height", "created_at",
    ):
        assert key in page["items"][0]
    assert "user_id" not in page["items"][0]


def test_owner_isolation_across_list_delete_export(env):
    _user_a, client_a, headers_a = _session(env, "alice@example.test")
    _user_b, client_b, headers_b = _session(env, "bob@example.test")
    payload = _image_bytes()
    url = _write(env.images_dir, "alice/secret.png", payload)
    added = _post_asset(client_a, headers_a, url=url, prompt="alice private")
    assert added.status_code == 200
    asset_id = added.json()["id"]

    # Bob sees nothing of Alice's.
    bob_page = client_b.get("/api/user/assets").json()
    assert bob_page["total"] == 0
    assert bob_page["items"] == []
    assert bob_page["quota"]["used_bytes"] == 0

    # Bob cannot read via id (no item endpoint exposes it; list ignores foreign rows).
    assert client_b.get(f"/api/user/assets/{asset_id}").status_code in (404, 405)
    # Bob cannot delete Alice's asset.
    bob_delete = client_b.delete(f"/api/user/assets/{asset_id}", headers=headers_b)
    assert bob_delete.status_code == 404
    assert bob_delete.json()["detail"]["code"] == "asset_not_found"
    # Bob cannot export Alice's asset (all-or-nothing).
    bob_export = client_b.post("/api/user/assets/export", json={"ids": [asset_id]}, headers=headers_b)
    assert bob_export.status_code == 404
    assert bob_export.json()["detail"]["code"] == "asset_not_found"
    # Bob's own asset + Alice's id is still rejected, no partial ZIP.
    bob_payload = _image_bytes(color=(1, 2, 3))
    bob_url = _write(env.images_dir, "bob/own.png", bob_payload)
    bob_added = _post_asset(client_b, headers_b, url=bob_url)
    bob_id = bob_added.json()["id"]
    mixed = client_b.post(
        "/api/user/assets/export", json={"ids": [bob_id, asset_id]}, headers=headers_b
    )
    assert mixed.status_code == 404
    assert mixed.headers.get("content-type") != "application/zip"

    # Alice's row is untouched by all of Bob's attempts.
    alice_page = client_a.get("/api/user/assets").json()
    assert alice_page["total"] == 1
    assert alice_page["items"][0]["id"] == asset_id
    assert alice_page["items"][0]["prompt"] == "alice private"
    # Bob's own export still works.
    own = client_b.post("/api/user/assets/export", json={"ids": [bob_id]}, headers=headers_b)
    assert own.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(own.content)).namelist()
    assert len(names) == 1

    # The same public image may be bookmarked independently by another user
    # (master bytes are shared), but rows and ownership stay per-user.
    bob_bookmark = _post_asset(client_b, headers_b, url=url)
    assert bob_bookmark.status_code == 200
    assert bob_bookmark.json()["id"] != asset_id
    assert client_b.get("/api/user/assets").json()["total"] == 2
    assert client_a.get("/api/user/assets").json()["total"] == 1


# ------------------------------------------------------------- filter / search


def test_source_filter_search_and_pagination(env):
    _user, client, headers = _session(env, "filter@example.test")
    img = lambda color: _write(env.images_dir, f"f-{color}.png", _image_bytes(color=(color, 10, 10)))
    first = _post_asset(client, headers, url=img(1), prompt="红色 猫咪 100%", model="gpt-image-2", source="manual").json()
    second = _post_asset(client, headers, url=img(2), prompt="蓝色 狗狗", model="seedream-4", source="generated").json()
    third = _post_asset(client, headers, url=img(3), prompt="another prompt", model="gpt-image-2", source="generated").json()

    generated = client.get("/api/user/assets?source=generated").json()
    assert generated["total"] == 2
    assert {item["id"] for item in generated["items"]} == {second["id"], third["id"]}
    assert all(item["source"] == "generated" for item in generated["items"])

    by_prompt = client.get("/api/user/assets?search=猫咪").json()
    assert by_prompt["total"] == 1
    assert by_prompt["items"][0]["id"] == first["id"]

    by_model = client.get("/api/user/assets?search=gpt-IMAGE").json()
    assert by_model["total"] == 2
    assert {item["id"] for item in by_model["items"]} == {first["id"], third["id"]}

    # LIKE wildcards are escaped: "%" matches the literal percent only.
    literal_percent = client.get("/api/user/assets?search=%25").json()
    assert literal_percent["total"] == 1
    assert literal_percent["items"][0]["id"] == first["id"]
    assert client.get("/api/user/assets?search=_").json()["total"] == 0

    combined = client.get("/api/user/assets?source=generated&search=蓝色").json()
    assert combined["total"] == 1
    assert combined["items"][0]["id"] == second["id"]

    page1 = client.get("/api/user/assets?limit=2&offset=0").json()
    page2 = client.get("/api/user/assets?limit=2&offset=2").json()
    assert page1["total"] == 3 and page2["total"] == 3
    assert page1["limit"] == 2 and page1["offset"] == 0
    assert page2["limit"] == 2 and page2["offset"] == 2
    assert len(page1["items"]) == 2 and len(page2["items"]) == 1
    all_ids = [item["id"] for item in page1["items"]] + [item["id"] for item in page2["items"]]
    assert len(set(all_ids)) == 3
    assert [item["id"] for item in client.get("/api/user/assets").json()["items"]] == all_ids

    assert client.get("/api/user/assets?limit=0").status_code == 422
    assert client.get("/api/user/assets?limit=101").status_code == 422
    assert client.get("/api/user/assets?offset=-1").status_code == 422
    assert client.get("/api/user/assets?search=" + "x" * 201).status_code == 422
    # A syntactically invalid source is a validation error, not a silent match.
    assert client.get("/api/user/assets?source=BAD%21").status_code == 400


# -------------------------------------------------------------- add validation


def test_add_validates_url_path_type_and_size(env, monkeypatch):
    _user, client, headers = _session(env, "validate@example.test")
    good = _image_bytes()
    good_url = _write(env.images_dir, "ok.png", good)

    for bad_url in (
        "https://evil.example/images/ok.png",
        "//evil.example/images/ok.png",
        "/images/../secret.png",
        "/images/%2e%2e/secret.png",
        "/images//ok.png",
        "/images/ok.png?x=1",
        "/images/ok.png#frag",
        "/images/ok.png%5C..%5Cx",
        "/image-thumbnails/ok.png",
        "C:/Windows/win.ini",
        "/etc/passwd",
        "images/ok.png",
        "javascript:alert(1)",
        "/images/",
        "/images/.",
        "/images/ok.png/../../x",
    ):
        response = _post_asset(client, headers, url=bad_url)
        assert response.status_code == 400, (bad_url, response.status_code, response.text)
        assert response.json()["detail"]["code"] == "invalid_asset"

    # Extra fields including user_id are forbidden: owner always comes from the session.
    extra = _post_asset(client, headers, url=good_url, user_id="someone-else")
    assert extra.status_code == 422
    assert client.get("/api/user/assets").json()["total"] == 0

    # Missing file / missing directories -> 404 (never read outside images_dir).
    missing = _post_asset(client, headers, url="/images/not-here.png")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "asset_not_found"

    # Unsupported magic bytes -> 415.
    _write(env.images_dir, "fake.png", b"this is not an image")
    fake = _post_asset(client, headers, url="/images/fake.png")
    assert fake.status_code == 415
    assert fake.json()["detail"]["code"] == "unsupported_asset_type"

    # Magic/extension mismatch -> 400.
    _write(env.images_dir, "wrong.jpg", good)
    wrong = _post_asset(client, headers, url="/images/wrong.jpg")
    assert wrong.status_code == 400
    assert wrong.json()["detail"]["code"] == "invalid_asset"

    # Empty file -> 400.
    _write(env.images_dir, "empty.png", b"")
    empty = _post_asset(client, headers, url="/images/empty.png")
    assert empty.status_code == 400

    # Truncated / corrupt PNG with a valid magic -> 400 not 500.
    _write(env.images_dir, "broken.png", good[:16])
    broken = _post_asset(client, headers, url="/images/broken.png")
    assert broken.status_code == 400

    # Absolute same-origin URL is canonicalized to the relative form.
    same_origin = _post_asset(client, headers, url="http://testserver" + good_url, source="manual")
    assert same_origin.status_code == 200, same_origin.text
    assert same_origin.json()["url"] == good_url
    # Credentials in the URL are refused even on the same host.
    credential = _post_asset(client, headers, url="http://user:pass@testserver" + good_url)
    assert credential.status_code == 400
    # A different scheme on the same host is accepted (reverse-proxy TLS case).
    https_same_host = _post_asset(client, headers, url="https://testserver" + good_url)
    assert https_same_host.status_code == 200

    # Thumbnails must be same-origin local paths too.
    bad_thumb = _post_asset(client, headers, url=good_url, thumb_url="https://evil.example/t.png")
    assert bad_thumb.status_code == 400
    good_thumb = _post_asset(
        client,
        headers,
        url=good_url,
        thumb_url="/image-thumbnails/ok.png",
    )
    assert good_thumb.status_code == 200
    assert good_thumb.json()["thumb_url"] == "/image-thumbnails/ok.png"

    # Other accepted public formats.
    for fmt, rel in (("JPEG", "ok.jpg"), ("WEBP", "ok.webp"), ("GIF", "ok.gif")):
        url = _write(env.images_dir, rel, _image_bytes(fmt=fmt))
        response = _post_asset(client, headers, url=url)
        assert response.status_code == 200, (fmt, response.text)

    # Only image assets exist today.
    assert _post_asset(client, headers, url=good_url, kind="video").status_code == 400

    # Per-asset size cap -> 413; the value is enforced server-side.
    monkeypatch.setattr(env.service, "_default_max_asset_bytes", len(good) - 1)
    too_big = _post_asset(client, headers, url=_write(env.images_dir, "big.png", good))
    assert too_big.status_code == 413
    assert too_big.json()["detail"]["code"] == "asset_too_large"
    monkeypatch.setattr(env.service, "_default_max_asset_bytes", len(good) + 1)

    # Service-level errors are importable and typed for direct callers.
    small_service = UserAssetService(env.db_url, images_dir=env.images_dir, max_asset_bytes=1)
    with pytest.raises(AssetTooLargeError):
        small_service.add(_user["id"], good_url)
    with pytest.raises(AssetUnsupportedTypeError):
        small_service_with_bad = UserAssetService(env.db_url, images_dir=env.images_dir)
        small_service_with_bad.add(_user["id"], "/images/fake.png")
    with pytest.raises(AssetNotFoundError):
        env.service.add(_user["id"], "/images/nope.png")
    with pytest.raises(AssetValidationError):
        env.service.add(_user["id"], "https://evil.example/images/x.png")
    with pytest.raises(AssetValidationError):
        env.service.list(_user["id"], limit=0)


# ---------------------------------------------------------- quota / soft delete


def test_quota_delete_is_soft_and_frees_space(env):
    user, client, headers = _session(env, "quota@example.test")
    img1 = _image_bytes(color=(1, 1, 1))
    img2 = _image_bytes(color=(2, 2, 2), size=(14, 14))
    url1 = _write(env.images_dir, "q/one.png", img1)
    url2 = _write(env.images_dir, "q/two.png", img2)

    limit = len(img1) + len(img2) - 1
    assert env.service.set_quota(user["id"], limit) == limit
    quota_after = client.get("/api/user/assets").json()["quota"]
    assert quota_after["limit_bytes"] == limit
    assert quota_after["used_bytes"] == 0

    first = _post_asset(client, headers, url=url1)
    assert first.status_code == 200
    first_id = first.json()["id"]
    assert first.json()["quota"]["used_bytes"] == len(img1)

    over = _post_asset(client, headers, url=url2)
    assert over.status_code == 507
    detail = over.json()["detail"]
    assert detail["code"] == "asset_quota_exceeded"
    assert detail["used_bytes"] == len(img1)
    assert detail["limit_bytes"] == limit
    assert detail["needed_bytes"] == len(img2)
    assert client.get("/api/user/assets").json()["total"] == 1

    # A duplicate never consumes extra quota, nor fails with 507.
    duplicate = _post_asset(client, headers, url=url1)
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["quota"]["used_bytes"] == len(img1)

    # A second user has an independent quota.
    _user_b, client_b, headers_b = _session(env, "quota-b@example.test")
    bob = _post_asset(client_b, headers_b, url=url2)
    assert bob.status_code == 200

    # Soft delete: metadata row keeps deleted_at, master file is untouched.
    deleted = client.delete(f"/api/user/assets/{first_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["ok"] is True
    assert deleted.json()["quota"]["used_bytes"] == 0
    assert deleted.json()["quota"]["asset_count"] == 0
    assert (env.images_dir / "q/one.png").is_file(), "delete must not remove the master image"
    with env.service.Session() as db:
        row = db.get(UserAssetModel, first_id)
        assert row is not None
        assert row.deleted_at
        assert row.user_id == user["id"]
    assert client.get("/api/user/assets").json()["total"] == 0
    # Deleting again (already deleted) -> 404, not 200.
    assert client.delete(f"/api/user/assets/{first_id}", headers=headers).status_code == 404

    # Space is immediately reusable; the deleted URL can be added again as a new row.
    # Raise the override to the exact combined size so both images fit.
    assert env.service.set_quota(user["id"], len(img1) + len(img2)) == len(img1) + len(img2)
    second = _post_asset(client, headers, url=url2)
    assert second.status_code == 200
    assert second.json()["id"] != first_id
    re_added = _post_asset(client, headers, url=url1)
    assert re_added.status_code == 200
    assert re_added.json()["id"] != first_id
    assert re_added.json()["quota"]["used_bytes"] == len(img1) + len(img2)

    # Clearing the per-user override returns to the installation default.
    assert env.service.set_quota(user["id"], 0) == 0
    assert client.get("/api/user/assets").json()["quota"]["limit_bytes"] == DEFAULT_QUOTA_BYTES
    with env.service.Session() as db:
        assert db.get(UserAssetQuotaModel, user["id"]) is None
    # Bob was unaffected by Alice's override changes.
    assert client_b.get("/api/user/assets").json()["quota"]["used_bytes"] == len(img2)


def test_quota_defaults_from_env_and_constructor(env, monkeypatch):
    user = {"id": "env-user"}
    monkeypatch.delenv("QINGMENG_USER_ASSET_QUOTA_BYTES", raising=False)
    monkeypatch.delenv("CHATGPT2API_USER_ASSET_QUOTA_BYTES", raising=False)
    default_service = UserAssetService(env.db_url, images_dir=env.images_dir)
    assert default_service.quota_bytes_for(user["id"]) == DEFAULT_QUOTA_BYTES
    assert DEFAULT_QUOTA_BYTES == 2 * 1024 * 1024 * 1024

    monkeypatch.setenv("QINGMENG_USER_ASSET_QUOTA_BYTES", "123456")
    env_service = UserAssetService(env.db_url, images_dir=env.images_dir)
    assert env_service.quota_bytes_for(user["id"]) == 123456

    override = UserAssetService(env.db_url, images_dir=env.images_dir, quota_bytes=777)
    assert override.quota_bytes_for(user["id"]) == 777

    # Bad env values fall back to the default instead of crashing startup.
    monkeypatch.setenv("QINGMENG_USER_ASSET_QUOTA_BYTES", "not-a-number")
    assert UserAssetService(env.db_url, images_dir=env.images_dir).quota_bytes_for(user["id"]) == DEFAULT_QUOTA_BYTES


# ------------------------------------------------------------------ ZIP export


def test_export_zip_content_names_and_owner_only(env):
    user_a, client_a, headers_a = _session(env, "zip-a@example.test")
    _user_b, client_b, headers_b = _session(env, "zip-b@example.test")
    p1 = _image_bytes(color=(10, 10, 10), size=(12, 12))
    p2 = _image_bytes(color=(20, 20, 20), size=(13, 13))
    a1 = _post_asset(client_a, headers_a, url=_write(env.images_dir, "zip/a.png", p1), model="gpt-image-2").json()
    a2 = _post_asset(client_a, headers_a, url=_write(env.images_dir, "zip/b.png", p2), model="model A").json()

    response = client_a.post(
        "/api/user/assets/export", json={"ids": [a1["id"], a2["id"]]}, headers=headers_a
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert "attachment" in response.headers["content-disposition"]
    assert ".zip" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    assert int(response.headers["content-length"]) == len(response.content)
    assert response.headers["x-asset-count"] == "2"

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = archive.namelist()
    expected_first = f"{a1['id']:04d}-gpt-image-2.png"
    expected_second = f"{a2['id']:04d}-model-a.png"
    assert names == [expected_first, expected_second]
    assert len(set(names)) == 2
    for name in names:
        assert "/" not in name and "\\" not in name and ".." not in name
    assert archive.read(expected_first) == p1
    assert archive.read(expected_second) == p2
    assert archive.testzip() is None

    # Duplicate ids in the request collapse to one entry; order follows the request.
    duplicate_ids = client_a.post(
        "/api/user/assets/export", json={"ids": [a2["id"], a1["id"], a2["id"]]}, headers=headers_a
    )
    assert duplicate_ids.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(duplicate_ids.content)).namelist() == [
        expected_second,
        expected_first,
    ]

    # Subset export contains only the selected asset.
    subset = client_a.post("/api/user/assets/export", json={"ids": [a2["id"]]}, headers=headers_a)
    assert subset.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(subset.content)).namelist() == [expected_second]

    # Foreign / mixed ids are 404 and produce no ZIP.
    assert client_b.post(
        "/api/user/assets/export", json={"ids": [a1["id"]]}, headers=headers_b
    ).status_code == 404
    b_own = _post_asset(client_b, headers_b, url=_write(env.images_dir, "zip/b-own.png", _image_bytes(color=(5, 5, 5)))).json()
    mixed = client_b.post(
        "/api/user/assets/export", json={"ids": [b_own["id"], a1["id"]]}, headers=headers_b
    )
    assert mixed.status_code == 404
    assert mixed.headers["content-type"] != "application/zip"
    assert client_b.post(
        "/api/user/assets/export", json={"ids": [b_own["id"]]}, headers=headers_b
    ).status_code == 200

    # Empty / oversized request bodies are rejected by validation.
    assert client_a.post("/api/user/assets/export", json={"ids": []}, headers=headers_a).status_code == 422
    assert client_a.post(
        "/api/user/assets/export", json={"ids": list(range(1, 102))}, headers=headers_a
    ).status_code == 422
    assert client_a.post(
        "/api/user/assets/export", json={"ids": [a1["id"]], "extra": 1}, headers=headers_a
    ).status_code == 422

    with pytest.raises(AssetExportLimitError):
        env.service.prepare_export(user_a["id"], list(range(1, 102)))
    with pytest.raises(AssetValidationError):
        env.service.prepare_export(user_a["id"], [])

    # Soft-deleted assets cannot be exported; their master file still exists.
    assert client_a.delete(f"/api/user/assets/{a1['id']}", headers=headers_a).status_code == 200
    after_delete = client_a.post(
        "/api/user/assets/export", json={"ids": [a1["id"]]}, headers=headers_a
    )
    assert after_delete.status_code == 404
    assert (env.images_dir / "zip/a.png").is_file()
    assert zipfile.ZipFile(io.BytesIO(client_a.post(
        "/api/user/assets/export", json={"ids": [a2["id"]]}, headers=headers_a
    ).content)).namelist() == [expected_second]

    # Missing master file -> explicit 404 with the asset id, never a partial ZIP.
    (env.images_dir / "zip/b.png").unlink()
    missing_file = client_a.post(
        "/api/user/assets/export", json={"ids": [a2["id"]]}, headers=headers_a
    )
    assert missing_file.status_code == 404
    assert missing_file.json()["detail"]["code"] == "asset_not_found"
    assert missing_file.json()["detail"]["asset_id"] == a2["id"]


def test_export_limits_are_enforced(env, monkeypatch):
    _user, client, headers = _session(env, "zip-limits@example.test")
    p1 = _image_bytes(color=(30, 30, 30))
    p2 = _image_bytes(color=(40, 40, 40))
    a1 = _post_asset(client, headers, url=_write(env.images_dir, "limits/a.png", p1)).json()
    a2 = _post_asset(client, headers, url=_write(env.images_dir, "limits/b.png", p2)).json()

    # 500 MB total cap (lowered for the test): no ZIP is produced.
    monkeypatch.setattr(asset_service_module, "EXPORT_MAX_BYTES", len(p1) + len(p2) - 1)
    too_large = client.post(
        "/api/user/assets/export", json={"ids": [a1["id"], a2["id"]]}, headers=headers
    )
    assert too_large.status_code == 413
    detail = too_large.json()["detail"]
    assert detail["code"] == "asset_export_limit_exceeded"
    assert detail["limit_bytes"] == len(p1) + len(p2) - 1
    assert detail["total_bytes"] == len(p1) + len(p2)
    monkeypatch.setattr(asset_service_module, "EXPORT_MAX_BYTES", len(p1) + len(p2))

    # 100-asset cap (lowered for the test).
    monkeypatch.setattr(asset_service_module, "EXPORT_MAX_ASSETS", 1)
    too_many = client.post(
        "/api/user/assets/export", json={"ids": [a1["id"], a2["id"]]}, headers=headers
    )
    assert too_many.status_code == 413
    assert too_many.json()["detail"]["code"] == "asset_export_limit_exceeded"
    assert too_many.json()["detail"]["limit"] == 1
    # service-level direct call raises the same typed error.
    with pytest.raises(AssetExportLimitError):
        env.service.prepare_export(_user["id"], [a1["id"], a2["id"]])
    monkeypatch.setattr(asset_service_module, "EXPORT_MAX_ASSETS", 100)

    # The public service helper still produces valid ZIP bytes.
    data = env.service.export_zip(_user["id"], [a1["id"], a2["id"]])
    assert zipfile.is_zipfile(io.BytesIO(data))
    assert zipfile.ZipFile(io.BytesIO(data)).namelist() == [
        f"{a1['id']:04d}-image.png",
        f"{a2['id']:04d}-image.png",
    ]


# ----------------------------------------------------- capture_generated_result


def test_capture_generated_result_best_effort_and_dedupe(env):
    user, _client, _headers = _session(env, "capture@example.test")
    p1 = _image_bytes(color=(50, 50, 50))
    p2 = _image_bytes(color=(60, 60, 60))
    u1 = _write(env.images_dir, "gen/1.png", p1)
    u2 = _write(env.images_dir, "gen/2.png", p2)

    result = env.service.capture_generated_result(
        user["id"],
        [u1, u2, "https://evil.example/images/x.png", "/images/missing.png"],
        call_id="call-gen-1",
        model="gpt-image-2",
        prompt="生成两张图",
        source="generated",
    )
    assert result["created"] == 2
    assert result["duplicates"] == 0
    assert result["failed"] == 2
    assert len(result["items"]) == 2
    assert {error["code"] for error in result["errors"]} == {"invalid_asset", "asset_not_found"}
    assert [item["url"] for item in result["items"]] == [u1, u2]
    for item in result["items"]:
        assert item["source"] == "generated"
        assert item["call_id"] == "call-gen-1"
        assert item["model"] == "gpt-image-2"
        assert item["prompt"] == "生成两张图"
        assert item["width"] > 0 and item["height"] > 0
    page = env.service.list(user["id"])
    assert page["total"] == 2

    # Re-running the same capture is idempotent per user.
    again = env.service.capture_generated_result(
        user["id"], [u1, u2], call_id="call-gen-1", model="gpt-image-2", prompt="生成两张图"
    )
    assert again["created"] == 0 and again["duplicates"] == 2 and again["failed"] == 0
    assert env.service.list(user["id"])["total"] == 2

    # A bare string is accepted; absolute URLs require an explicit allowed origin.
    u3 = _write(env.images_dir, "gen/3.png", _image_bytes(color=(70, 70, 70)))
    one = env.service.capture_generated_result(user["id"], u3, source="generated")
    assert one["created"] == 1 and one["failed"] == 0
    absolute = "https://portal.example" + _write(env.images_dir, "gen/4.png", _image_bytes(color=(80, 80, 80)))
    rejected = env.service.capture_generated_result(user["id"], absolute, source="generated")
    assert rejected["failed"] == 1 and rejected["created"] == 0
    accepted = env.service.capture_generated_result(
        user["id"], absolute, source="generated", allowed_origins=("https://portal.example",)
    )
    assert accepted["created"] == 1 and accepted["failed"] == 0
    assert accepted["items"][0]["url"].startswith("/images/gen/4.png")

    # Thumbnails are positional and stored only when valid.
    u5 = _write(env.images_dir, "gen/5.png", _image_bytes(color=(90, 90, 90)))
    with_thumb = env.service.capture_generated_result(
        user["id"],
        [u5],
        thumb_urls=["/image-thumbnails/gen/5.png"],
        source="generated",
    )
    assert with_thumb["created"] == 1
    assert with_thumb["items"][0]["thumb_url"] == "/image-thumbnails/gen/5.png"

    # Empty input is a no-op summary.
    empty = env.service.capture_generated_result(user["id"], [])
    assert empty == {"created": 0, "duplicates": 0, "failed": 0, "items": [], "errors": []}


# ---------------------------------------------------- cleanup reference hook


def test_referenced_paths_only_lists_active_assets(env):
    user_a, client_a, headers_a = _session(env, "refs-a@example.test")
    user_b, client_b, headers_b = _session(env, "refs-b@example.test")
    a1 = _post_asset(client_a, headers_a, url=_write(env.images_dir, "refs/a1.png", _image_bytes())).json()
    a2 = _post_asset(client_a, headers_a, url=_write(env.images_dir, "refs/a2.png", _image_bytes(color=(1, 1, 1)))).json()
    _post_asset(client_b, headers_b, url=_write(env.images_dir, "refs/b1.png", _image_bytes(color=(2, 2, 2))))
    assert env.service.referenced_paths() == {"refs/a1.png", "refs/a2.png", "refs/b1.png"}
    assert env.service.referenced_paths(user_id=user_a["id"]) == {"refs/a1.png", "refs/a2.png"}
    assert client_a.delete(f"/api/user/assets/{a1['id']}", headers=headers_a).status_code == 200
    assert env.service.referenced_paths(user_id=user_a["id"]) == {"refs/a2.png"}
    assert env.service.referenced_paths(user_id=user_b["id"]) == {"refs/b1.png"}
    assert a2["id"] > 0


# ------------------------------------------------------- app router registration


def test_app_registers_asset_routes():
    from api.app import create_app

    paths = {getattr(route, "path", "") for route in create_app().routes}
    assert "/api/user/assets" in paths
    assert "/api/user/assets/{asset_id}" in paths
    assert "/api/user/assets/export" in paths
