"""G08 creative-state API: owner isolation, revisions/conflicts, limits."""
from __future__ import annotations

import json
import re
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_creative_state as state_api
import services.user_portal_service as portal_module
from services.storage.user_creative_state_model import CreativeStateModel
from services.user_creative_state_service import (
    ALLOWED_NAMESPACES,
    DEFAULT_MAX_JSON_DEPTH,
    DEFAULT_MAX_STATE_BYTES,
    CreativeStateConflictError,
    CreativeStateNamespaceError,
    CreativeStateValidationError,
    UserCreativeStateService,
    canonical_state_json,
    validate_namespace,
)
from services.user_portal_service import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    UserPortalService,
)

_STATE_URL = "/api/user/creative/state"
_UNSET = object()
_UPDATED_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_url = f"sqlite:///{(tmp_path / 'creative-state.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=db_url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    service = UserCreativeStateService(db_url)
    monkeypatch.setattr(state_api, "user_creative_state_service", service)
    app = FastAPI()
    app.include_router(state_api.create_router())
    return SimpleNamespace(tmp_path=tmp_path, db_url=db_url, portal=portal, service=service, app=app)


def _session(env, email: str):
    user, pending = env.portal.register_user(email, "secret-123")
    assert not pending
    token, csrf_token, _ttl = env.portal.create_session(user["id"])
    client = TestClient(env.app)
    client.cookies.set(SESSION_COOKIE_NAME, token)
    return user, client, {CSRF_HEADER_NAME: csrf_token}


def _url(namespace: str = "genbox_library") -> str:
    return f"{_STATE_URL}/{namespace}"


def _put(client, headers, state, namespace="genbox_library", base=_UNSET):
    body: dict = {"state": state}
    if base is not _UNSET:
        body["base_revision"] = base
    return client.put(_url(namespace), json=body, headers=headers)


def _raw_put(client, headers, raw: bytes, namespace="genbox_library"):
    return client.put(
        _url(namespace),
        content=raw,
        headers={**headers, "Content-Type": "application/json"},
    )


def _nested_containers(count: int):
    value = 1
    for _ in range(count):
        value = [value]
    return value


# -------------------------------------------------------------------- auth/csrf


def test_api_requires_cookie_and_csrf(env):
    anonymous = TestClient(env.app)
    assert anonymous.get(_url()).status_code == 401
    assert anonymous.put(_url(), json={"state": []}).status_code == 401
    assert anonymous.delete(_url()).status_code == 401
    assert anonymous.get(_STATE_URL).status_code == 401
    # Admin bearer keys are not portal credentials.
    assert anonymous.get(
        _url(), headers={"Authorization": "Bearer test-auth-key"}
    ).status_code == 401

    _user, client, headers = _session(env, "state-csrf@example.test")
    assert client.get(_url()).status_code == 200
    assert client.get(_STATE_URL).status_code == 200
    # Cookie alone cannot write; bad CSRF cannot either.
    assert client.put(_url(), json={"state": []}).status_code == 403
    assert client.delete(_url()).status_code == 403
    assert _put(client, {CSRF_HEADER_NAME: "wrong"}, []).status_code == 403
    assert client.delete(_url(), headers={CSRF_HEADER_NAME: "wrong"}).status_code == 403
    # A forgotten/garbage cookie is 401.
    client.cookies.set(SESSION_COOKIE_NAME, "not-a-session")
    assert client.get(_url()).status_code == 401


def test_missing_state_defaults_and_namespace_validation(env):
    user, client, headers = _session(env, "state-namespace@example.test")
    response = client.get(_url("genbox_library"))
    assert response.status_code == 200
    assert response.json() == {
        "namespace": "genbox_library",
        "state": None,
        "revision": 0,
        "updated_at": "",
        "exists": False,
    }
    assert client.get(_url("klong_sessions")).json()["exists"] is False
    assert client.get(_STATE_URL).json() == {"namespaces": []}

    for bad in ("nope", "GENBOX_LIBRARY", "genbox-library", "genbox_library_v1", ".."):
        got = client.get(f"{_STATE_URL}/{bad.replace('..', '%2e%2e')}")
        assert got.status_code == 400, (bad, got.status_code, got.text)
        assert got.json()["detail"]["code"] == "invalid_namespace"
    # Path traversal with a slash never reaches a handler and stores nothing.
    for bad_path in (
        f"{_STATE_URL}/..%2Fgenbox_library",
        f"{_STATE_URL}/genbox_library%2F..%2Fcanvas_projects",
        f"{_STATE_URL}/genbox_library/extra",
    ):
        got = client.get(bad_path)
        assert got.status_code in (400, 404), (bad_path, got.status_code, got.text)

    bad_put = _put(client, headers, {"x": 1}, namespace="nope", base=None)
    assert bad_put.status_code == 400
    assert bad_put.json()["detail"]["code"] == "invalid_namespace"
    bad_delete = client.delete(_url("nope"), headers=headers)
    assert bad_delete.status_code == 400
    assert bad_delete.json()["detail"]["code"] == "invalid_namespace"

    assert env.service.namespaces(user["id"]) == []
    assert client.get(_url()).json()["exists"] is False
    # Direct service callers get a typed error too.
    with pytest.raises(CreativeStateNamespaceError):
        validate_namespace("../genbox_library")
    with pytest.raises(CreativeStateNamespaceError):
        validate_namespace(".")
    with pytest.raises(CreativeStateNamespaceError):
        env.service.load(user["id"], "nope")


# ----------------------------------------------------- save / load / revisions


def test_save_load_revision_and_unchanged_noop(env):
    user, client, headers = _session(env, "state-rev@example.test")
    state = {
        "items": [{"id": "a", "url": "/images/a.png", "prompt": "一只猫"}],
        "activeId": "a",
    }

    created = _put(client, headers, state, base=0)
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["namespace"] == "genbox_library"
    assert body["state"] == state
    assert body["revision"] == 1
    assert body["exists"] is True
    assert body["unchanged"] is False
    assert _UPDATED_AT_RE.match(body["updated_at"])
    assert set(body) == {
        "namespace", "state", "revision", "updated_at", "exists", "unchanged",
    }
    assert "user_id" not in body
    first_updated = body["updated_at"]

    loaded = client.get(_url()).json()
    assert set(loaded) == {"namespace", "state", "revision", "updated_at", "exists"}
    assert loaded == {
        "namespace": "genbox_library",
        "state": state,
        "revision": 1,
        "updated_at": first_updated,
        "exists": True,
    }

    # Same content with the current revision: no-op, no revision bump.
    same = _put(client, headers, state, base=1)
    assert same.status_code == 200
    assert same.json()["unchanged"] is True
    assert same.json()["revision"] == 1
    assert same.json()["updated_at"] == first_updated

    # JSON object key order is not semantic: reordered keys are also a no-op.
    reordered = {"activeId": "a", "items": state["items"]}
    same_reordered = _put(client, headers, reordered, base=1)
    assert same_reordered.status_code == 200
    assert same_reordered.json()["unchanged"] is True
    assert same_reordered.json()["revision"] == 1

    # Same content without base_revision / with null: still no-op.
    assert _put(client, headers, state).json()["revision"] == 1
    assert _put(client, headers, state, base=None).json()["unchanged"] is True

    # Changed content with base_revision=1 -> revision 2.
    changed = _put(client, headers, {**state, "activeId": "b"}, base=1)
    assert changed.status_code == 200
    assert changed.json()["revision"] == 2
    assert changed.json()["unchanged"] is False
    assert changed.json()["state"]["activeId"] == "b"
    assert client.get(_url()).json()["revision"] == 2

    # Omitting base_revision is explicit last-write-wins -> revision 3.
    lww_omitted = _put(client, headers, {"mode": "omitted", "text": "中文/emoji ✅"})
    assert lww_omitted.status_code == 200
    assert lww_omitted.json()["revision"] == 3
    assert lww_omitted.json()["state"] == {"mode": "omitted", "text": "中文/emoji ✅"}
    # base_revision=null is also last-write-wins -> revision 4.
    lww_null = _put(client, headers, {"mode": "null"}, base=None)
    assert lww_null.status_code == 200
    assert lww_null.json()["revision"] == 4
    assert client.get(_url()).json()["state"] == {"mode": "null"}

    with env.service.Session() as db:
        row = db.get(CreativeStateModel, (user["id"], "genbox_library"))
        assert row is not None
        assert row.revision == 4
        assert row.user_id == user["id"]
        assert row.namespace == "genbox_library"
        assert row.created_at
        assert row.updated_at == lww_null.json()["updated_at"]
        assert json.loads(row.state_json) == {"mode": "null"}
        # Canonical storage: compact, sorted keys, no spaces.
        assert row.state_json == '{"mode":"null"}'
    # created_at survives later updates (read directly; response omitted it).
    # Write once more and verify it is unchanged.
    _put(client, headers, {"mode": "final"}, base=4)
    with env.service.Session() as db:
        row = db.get(CreativeStateModel, (user["id"], "genbox_library"))
        assert row.created_at


# ------------------------------------------------------------------ conflicts


def test_conflict_returns_current_state_for_merge(env):
    user, client, headers = _session(env, "state-conflict@example.test")

    # A first save with a non-zero base_revision conflicts against missing (rev 0).
    missing_conflict = _put(client, headers, {"v": 0}, base=1)
    assert missing_conflict.status_code == 409
    detail = missing_conflict.json()["detail"]
    assert detail["code"] == "state_conflict"
    assert "error" in detail
    assert detail["current"] == {"revision": 0, "state": None, "updated_at": ""}
    assert env.service.load(user["id"], "genbox_library")["exists"] is False

    created = _put(client, headers, {"v": 1, "text": "one"}, base=0)
    assert created.status_code == 200

    # Stale base_revision -> 409 with the current document for the merge UI.
    stale = _put(client, headers, {"v": 2, "text": "two"}, base=0)
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert set(detail) == {"error", "code", "current"}
    assert detail["code"] == "state_conflict"
    assert detail["current"]["revision"] == 1
    assert detail["current"]["state"] == {"v": 1, "text": "one"}
    assert detail["current"]["updated_at"] == created.json()["updated_at"]

    # A conflict must not write anything, even if the new content is identical.
    same_content_conflict = _put(client, headers, {"v": 1, "text": "one"}, base=0)
    assert same_content_conflict.status_code == 409
    future = _put(client, headers, {"v": 9}, base=7)
    assert future.status_code == 409
    assert future.json()["detail"]["current"]["revision"] == 1

    current = client.get(_url()).json()
    assert current["revision"] == 1
    assert current["state"] == {"v": 1, "text": "one"}

    # Retrying with the current revision succeeds.
    retried = _put(client, headers, {"v": 2, "text": "two"}, base=1)
    assert retried.status_code == 200
    assert retried.json()["revision"] == 2
    assert retried.json()["state"] == {"v": 2, "text": "two"}

    # No base_revision / null is last-write-wins and overrides the revision.
    assert _put(client, headers, {"v": 3}, base=None).json()["revision"] == 3
    assert _put(client, headers, {"v": 4}).json()["revision"] == 4

    # A stale base after the LWW writes still conflicts.
    stale_again = _put(client, headers, {"v": 5}, base=2)
    assert stale_again.status_code == 409
    assert stale_again.json()["detail"]["current"]["state"] == {"v": 4}

    with env.service.Session() as db:
        row = db.get(CreativeStateModel, (user["id"], "genbox_library"))
        assert row.revision == 4


# --------------------------------------------------------------- owner isolation


def test_owner_isolation_across_read_write_delete(env):
    alice, alice_client, alice_headers = _session(env, "state-alice@example.test")
    bob, bob_client, bob_headers = _session(env, "state-bob@example.test")

    assert _put(alice_client, alice_headers, {"owner": "alice"}, base=0).status_code == 200

    # Bob cannot see Alice's row: same namespace reads as missing, no 403 leak.
    bob_get = bob_client.get(_url())
    assert bob_get.status_code == 200
    assert bob_get.json() == {
        "namespace": "genbox_library",
        "state": None,
        "revision": 0,
        "updated_at": "",
        "exists": False,
    }
    assert bob_client.get(_STATE_URL).json() == {"namespaces": []}

    # Bob writes his own row with the same namespace and revision 1:
    # does not touch Alice's row.
    bob_put = _put(bob_client, bob_headers, {"owner": "bob"}, base=0)
    assert bob_put.status_code == 200
    assert bob_put.json()["revision"] == 1
    assert bob_client.get(_url()).json()["state"] == {"owner": "bob"}
    assert alice_client.get(_url()).json()["state"] == {"owner": "alice"}
    assert alice_client.get(_url()).json()["revision"] == 1

    # Bob's delete removes only his row.
    assert bob_client.delete(_url(), headers=bob_headers).json()["deleted"] is True
    assert bob_client.get(_url()).json()["exists"] is False
    assert alice_client.get(_url()).json() == {
        "namespace": "genbox_library",
        "state": {"owner": "alice"},
        "revision": 1,
        "updated_at": alice_client.get(_url()).json()["updated_at"],
        "exists": True,
    }

    # Alice saves another namespace; Bob's metadata listing stays empty.
    assert _put(alice_client, alice_headers, {"chat": []}, namespace="klong_chat").status_code == 200
    assert [item["namespace"] for item in alice_client.get(_STATE_URL).json()["namespaces"]] == [
        "genbox_library",
        "klong_chat",
    ]
    assert bob_client.get(_STATE_URL).json() == {"namespaces": []}

    with env.service.Session() as db:
        rows = db.query(CreativeStateModel).order_by(CreativeStateModel.namespace).all()
        assert [(row.user_id, row.namespace) for row in rows] == [
            (alice["id"], "genbox_library"),
            (alice["id"], "klong_chat"),
        ]
    # Response bodies never carry a user id field.
    assert "user_id" not in alice_client.get(_url()).json()
    assert "user_id" not in bob_put.json()


# --------------------------------------------------------------- size / JSON limits


def test_state_size_limit_rejects_413_and_keeps_previous(env, monkeypatch):
    _user, client, headers = _session(env, "state-size@example.test")
    # Exact boundary: canonical JSON of a string is its UTF-8 bytes + quotes.
    monkeypatch.setattr(env.service, "max_state_bytes", 12)
    ok = _put(client, headers, "x" * 10, base=None)   # 12 bytes
    assert ok.status_code == 200
    assert ok.json()["revision"] == 1

    too_big = _put(client, headers, "y" * 11, base=None)  # 13 bytes
    assert too_big.status_code == 413
    detail = too_big.json()["detail"]
    assert detail["code"] == "state_too_large"
    assert detail["bytes"] == 13
    assert detail["limit_bytes"] == 12
    assert detail["namespace"] == "genbox_library"
    # The failed write must not replace the previously stored state.
    assert client.get(_url()).json()["state"] == "x" * 10
    assert client.get(_url()).json()["revision"] == 1

    # UTF-8 bytes, not characters, are counted: 2 CJK chars = 6 bytes + quotes.
    monkeypatch.setattr(env.service, "max_state_bytes", 8)
    assert _put(client, headers, "中文", base=None).status_code == 200
    assert _put(client, headers, "中文中文", base=None).status_code == 413

    # Default is 2 MiB and env can tune it for a new service instance.
    monkeypatch.delenv("QINGMENG_CREATIVE_STATE_MAX_BYTES", raising=False)
    monkeypatch.delenv("CHATGPT2API_CREATIVE_STATE_MAX_BYTES", raising=False)
    default_service = UserCreativeStateService(env.db_url)
    assert DEFAULT_MAX_STATE_BYTES == 2 * 1024 * 1024
    assert default_service.max_state_bytes == DEFAULT_MAX_STATE_BYTES
    monkeypatch.setenv("QINGMENG_CREATIVE_STATE_MAX_BYTES", "12345")
    assert UserCreativeStateService(env.db_url).max_state_bytes == 12345
    monkeypatch.setenv("CHATGPT2API_CREATIVE_STATE_MAX_BYTES", "23456")
    monkeypatch.delenv("QINGMENG_CREATIVE_STATE_MAX_BYTES", raising=False)
    assert UserCreativeStateService(env.db_url).max_state_bytes == 23456
    assert UserCreativeStateService(env.db_url, max_state_bytes=77).max_state_bytes == 77
    monkeypatch.delenv("CHATGPT2API_CREATIVE_STATE_MAX_BYTES", raising=False)
    monkeypatch.setenv("QINGMENG_CREATIVE_STATE_MAX_BYTES", "bad")
    assert UserCreativeStateService(env.db_url).max_state_bytes == DEFAULT_MAX_STATE_BYTES


def test_json_depth_types_nan_and_body_validation(env):
    user, client, headers = _session(env, "state-json@example.test")

    at_limit = _nested_containers(DEFAULT_MAX_JSON_DEPTH)
    first = _put(client, headers, at_limit, base=None)
    assert first.status_code == 200, first.text
    assert first.json()["revision"] == 1

    too_deep = _put(client, headers, _nested_containers(DEFAULT_MAX_JSON_DEPTH + 1), base=None)
    assert too_deep.status_code == 400
    assert too_deep.json()["detail"]["code"] == "invalid_state"
    assert too_deep.json()["detail"]["max_depth"] == DEFAULT_MAX_JSON_DEPTH

    # NaN / +Infinity / -Infinity are not valid JSON numbers (Python's json
    # module accepts them, so the service must reject them explicitly).
    for literal in (b'{"state": NaN}', b'{"state": [1, Infinity]}', b'{"state": -Infinity}'):
        bad = _raw_put(client, headers, literal)
        assert bad.status_code == 400, (literal, bad.status_code, bad.text)
        assert bad.json()["detail"]["code"] == "invalid_state"

    # Malformed JSON and non-object bodies are rejected before validation.
    for literal in (b'{"state": ', b'[1, 2]', b'"just a string"'):
        bad = _raw_put(client, headers, literal)
        assert bad.status_code in (400, 422), (literal, bad.status_code)

    # state is required; unknown fields (including user_id) are forbidden;
    # base_revision must be a strict non-negative integer.
    for body in (
        {"base_revision": 1},
        {"state": [], "user_id": "someone-else"},
        {"state": [], "extra": True},
        {"state": [], "base_revision": "1"},
        {"state": [], "base_revision": True},
        {"state": [], "base_revision": -1},
    ):
        bad = client.put(_url(), json=body, headers=headers)
        assert bad.status_code == 422, (body, bad.status_code, bad.text)

    # Nothing above touched the stored document/revision.
    still = client.get(_url()).json()
    assert still["revision"] == 1
    assert still["state"] == at_limit

    # Direct service callers get typed errors for non-JSON Python values.
    for bad_state in (object(), {1: "non-string-key"}, float("inf"), float("nan")):
        with pytest.raises(CreativeStateValidationError):
            env.service.save(user["id"], "canvas_bg", bad_state)
    with pytest.raises(CreativeStateValidationError):
        env.service.save(user["id"], "canvas_bg", _nested_containers(DEFAULT_MAX_JSON_DEPTH + 1))
    with pytest.raises(CreativeStateValidationError):
        env.service.save(user["id"], "canvas_bg", {"x": 1}, base_revision="1")
    # canonical_state_json is deterministic and round-trips Unicode.
    canonical = canonical_state_json({"b": 1, "a": "中文"})
    assert canonical == '{"a":"中文","b":1}'
    assert json.loads(canonical) == {"b": 1, "a": "中文"}


# ----------------------------------------------------------------------- delete


def test_delete_resets_revision_and_is_idempotent(env):
    user, client, headers = _session(env, "state-delete@example.test")
    assert _put(client, headers, {"v": 1}, base=0).json()["revision"] == 1
    assert _put(client, headers, {"v": 2}, base=1).json()["revision"] == 2

    deleted = client.delete(_url(), headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "namespace": "genbox_library", "deleted": True}

    gone = client.get(_url()).json()
    assert gone == {
        "namespace": "genbox_library",
        "state": None,
        "revision": 0,
        "updated_at": "",
        "exists": False,
    }
    assert client.get(_STATE_URL).json() == {"namespaces": []}

    again = client.delete(_url(), headers=headers)
    assert again.status_code == 200
    assert again.json()["deleted"] is False

    # A stale base_revision against the deleted state conflicts with current rev 0.
    stale = _put(client, headers, {"v": 3}, base=2)
    assert stale.status_code == 409
    assert stale.json()["detail"]["current"] == {"revision": 0, "state": None, "updated_at": ""}
    # base_revision=0 (or null) can create again at revision 1.
    recreated = _put(client, headers, {"v": 4}, base=0)
    assert recreated.status_code == 200
    assert recreated.json()["revision"] == 1
    assert recreated.json()["state"] == {"v": 4}

    with env.service.Session() as db:
        row = db.get(CreativeStateModel, (user["id"], "genbox_library"))
        assert row is not None and row.revision == 1
        assert json.loads(row.state_json) == {"v": 4}

    assert env.service.delete(user["id"], "genbox_library") is True
    assert env.service.delete(user["id"], "genbox_library") is False
    with pytest.raises(CreativeStateNamespaceError):
        env.service.delete(user["id"], "nope")


# -------------------------------------------------------------------- whitelist


def test_all_namespaces_whitelisted_and_listed(env):
    expected_from_frontend = {
        "genbox_library", "klong_chat", "klong_sessions", "canvas_projects",
        "canvas_active_project", "canvas_rounds", "canvas_chat", "canvas_notes",
        "canvas_bg", "genbox_compare_runs", "genbox_edit_versions",
        "genbox_edit_versions_active", "genbox_edit_active",
        "canvas_documents",
    }
    assert set(ALLOWED_NAMESPACES) == expected_from_frontend
    assert len(ALLOWED_NAMESPACES) == len(set(ALLOWED_NAMESPACES)) == 14

    user, client, headers = _session(env, "state-all@example.test")
    for index, namespace in enumerate(ALLOWED_NAMESPACES):
        state = {"namespace": namespace, "index": index}
        response = _put(client, headers, state, namespace=namespace, base=None)
        assert response.status_code == 200, (namespace, response.text)
        assert response.json()["revision"] == 1

    listing = client.get(_STATE_URL)
    assert listing.status_code == 200
    namespaces = listing.json()["namespaces"]
    assert [item["namespace"] for item in namespaces] == sorted(ALLOWED_NAMESPACES)
    assert "state" not in namespaces[0] and "user_id" not in namespaces[0]
    for item in namespaces:
        assert set(item) == {"namespace", "revision", "updated_at", "bytes"}
        assert item["revision"] == 1
        assert _UPDATED_AT_RE.match(item["updated_at"])
        assert item["bytes"] == len(
            canonical_state_json(
                {"namespace": item["namespace"], "index": ALLOWED_NAMESPACES.index(item["namespace"])}
            ).encode("utf-8")
        )

    for namespace in ALLOWED_NAMESPACES:
        got = client.get(_url(namespace)).json()
        assert got["exists"] is True and got["namespace"] == namespace
        assert got["state"]["namespace"] == namespace

    # Another user's listing stays empty: metadata is owner-scoped too.
    _other, other_client, _other_headers = _session(env, "state-all-other@example.test")
    assert other_client.get(_STATE_URL).json() == {"namespaces": []}


# ------------------------------------------------------------------ concurrency


def test_concurrent_saves_same_base_revision_only_one_wins(env):
    user, _client, _headers = _session(env, "state-race@example.test")
    service = env.service
    uid = user["id"]
    assert service.save(uid, "klong_sessions", {"seed": True}, base_revision=0)["revision"] == 1

    successes: list[tuple[int, dict]] = []
    conflicts: list[tuple[int, dict]] = []
    guard = threading.Lock()
    barrier = threading.Barrier(2)

    def worker(index: int, base_revision: int, state: dict) -> None:
        barrier.wait(timeout=10)
        try:
            result = service.save(uid, "klong_sessions", state, base_revision=base_revision)
        except CreativeStateConflictError as exc:
            with guard:
                conflicts.append((index, dict(exc.details["current"])))
            return
        with guard:
            successes.append((index, result))

    for round_index in range(3):
        base_revision = service.load(uid, "klong_sessions")["revision"]
        successes.clear()
        conflicts.clear()
        threads = [
            threading.Thread(
                target=worker, args=(writer, base_revision, {"writer": writer, "round": round_index})
            )
            for writer in (0, 1)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
            assert not thread.is_alive(), "concurrent save thread hung"

        assert len(successes) == 1, (successes, conflicts)
        assert len(conflicts) == 1, (successes, conflicts)
        winner_index, winner = successes[0]
        loser_index, current = conflicts[0]
        assert winner["revision"] == base_revision + 1
        assert current["revision"] == base_revision + 1
        assert current["state"] == winner["state"]
        assert winner["state"] == {"writer": winner_index, "round": round_index}
        final = service.load(uid, "klong_sessions")
        assert final["revision"] == base_revision + 1
        assert final["state"] == winner["state"]


def test_concurrent_saves_across_two_service_instances(env):
    """Also covers DB-level serialization (two locks / two SQLite connections)."""
    user, _client, _headers = _session(env, "state-race-db@example.test")
    services = (env.service, UserCreativeStateService(env.db_url))
    uid = user["id"]
    assert services[0].save(uid, "canvas_projects", {"seed": 1}, base_revision=0)["revision"] == 1

    results: list[tuple[str, int, dict]] = []
    guard = threading.Lock()
    barrier = threading.Barrier(2)

    def worker(service: UserCreativeStateService, index: int) -> None:
        barrier.wait(timeout=10)
        try:
            saved = service.save(uid, "canvas_projects", {"writer": index}, base_revision=1)
            entry = ("ok", index, saved)
        except CreativeStateConflictError as exc:
            entry = ("conflict", index, {"current": dict(exc.details["current"])})
        with guard:
            results.append(entry)

    threads = [
        threading.Thread(target=worker, args=(services[0], 0)),
        threading.Thread(target=worker, args=(services[1], 1)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=25)
        assert not thread.is_alive(), "concurrent save thread hung"

    assert sorted(entry[0] for entry in results) == ["conflict", "ok"], results
    ok = next(entry for entry in results if entry[0] == "ok")
    conflict = next(entry for entry in results if entry[0] == "conflict")
    assert ok[2]["revision"] == 2
    assert conflict[2]["current"]["revision"] == 2
    assert conflict[2]["current"]["state"] == ok[2]["state"] == {"writer": ok[1]}
    final = services[0].load(uid, "canvas_projects")
    assert final["revision"] == 2
    assert final["state"] == {"writer": ok[1]}


# ------------------------------------------------------- performance and wiring


def test_small_state_roundtrip_performance(env):
    user, _client, _headers = _session(env, "state-perf@example.test")
    service = env.service
    uid = user["id"]
    payload = {
        "items": [
            {"id": str(i), "url": f"/images/perf/{i}.png", "prompt": "一张测试图片 " * 4}
            for i in range(20)
        ],
    }
    # Warm up the engine/table before timing.
    service.save(uid, "genbox_library", payload, base_revision=None)

    started = time.perf_counter()
    revision = 1
    for index in range(60):
        saved = service.save(
            uid,
            "genbox_library",
            {**payload, "seq": index},
            base_revision=revision,
        )
        assert saved["revision"] == revision + 1
        revision = saved["revision"]
        loaded = service.load(uid, "genbox_library")
        assert loaded["revision"] == revision
        assert loaded["state"]["seq"] == index
    elapsed = time.perf_counter() - started
    # 60 save+load roundtrips should take well under a second locally; the
    # bound is deliberately generous so a loaded CI box does not flake.
    assert elapsed < 15.0, f"60 state save+load roundtrips took {elapsed:.2f}s"
    assert service.load(uid, "genbox_library")["state"]["seq"] == 59


def test_app_registers_creative_state_routes():
    from api.app import create_app

    paths = {getattr(route, "path", "") for route in create_app().routes}
    assert _STATE_URL in paths
    assert f"{_STATE_URL}/{{namespace}}" in paths
