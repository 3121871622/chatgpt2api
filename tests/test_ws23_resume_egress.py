"""WS23: resume polling must honour the image egress reservation.

Generation acquires a per-egress image lease before contacting upstream.  The
resume-poll worker previously built a bare ``OpenAIBackendAPI()`` and therefore
polled/downloaded without that lease, allowing an egress to exceed its
configured image concurrency limit.  These tests pin the backend constructor
contract and the failure-path release.
"""

from __future__ import annotations

import copy
import threading
import time

import pytest

import services.image_task_service as image_task_module
import services.openai_backend_api as openai_backend_module
import services.protocol.conversation as conversation_module
from services.image_task_service import ImageTaskService
from services.proxy_health import proxy_health
from services.proxy_service import ProxyRuntimeProfile, ProxySettingsStore

TASK_KEY = "anonymous:task-1"
CONVERSATION_ID = "conv-resume-1"


def _reserved_profile() -> ProxyRuntimeProfile:
    return ProxyRuntimeProfile(
        proxy_url="http://127.0.0.1:18080",
        proxy_source="default_group",
        egress_key="group:g1:node-a",
        egress_label="g1/node-a",
        proxy_group_id="g1",
        proxy_node_id="node-a",
        proxy_node_name="node-a",
        image_concurrency_limit=1,
        image_egress_reserved=True,
        egress_mode="proxy",
    )


class _RecordingProxySettings:
    def __init__(self) -> None:
        self.acquired: list[ProxyRuntimeProfile] = []
        self.released: list[ProxyRuntimeProfile] = []
        self.acquire_error: Exception | None = None

    def acquire_image_egress(self, profile, *, deadline_monotonic=None) -> int:
        if self.acquire_error is not None:
            raise self.acquire_error
        self.acquired.append(profile)
        return 0

    def release_image_egress(self, profile) -> None:
        self.released.append(profile)


class _MemoryStore:
    def __init__(self, data: dict | None = None) -> None:
        self.data = copy.deepcopy(data or {})

    def get(self) -> dict:
        return copy.deepcopy(self.data)

    def update(self, values: dict) -> dict:
        self.data.update(copy.deepcopy(dict(values)))
        return self.get()

    def get_proxy_runtime_settings(self) -> dict:
        runtime = self.data.get("proxy_runtime")
        return copy.deepcopy(runtime) if isinstance(runtime, dict) else {}


def _settings_with_group(limit: int = 1) -> ProxySettingsStore:
    main_store = _MemoryStore({"account_groups": [], "proxy_runtime": {}})
    proxy_store = _MemoryStore({
        "proxy": "group:g1",
        "fallback_proxy": "",
        "proxy_groups": [{
            "id": "g1",
            "name": "g1",
            "strategy": "request_random",
            "rotation_interval_minutes": 0,
            "enabled": True,
            "notes": "",
            "nodes": [{
                "id": "node-a",
                "name": "node-a",
                "url": "http://127.0.0.1:18080",
                "enabled": True,
                "image_concurrency_limit": limit,
            }],
        }],
    })
    return ProxySettingsStore(config_store=main_store, proxy_repository=proxy_store)


def _make_service() -> ImageTaskService:
    service = object.__new__(ImageTaskService)
    service._lock = threading.RLock()
    service._tasks = {
        TASK_KEY: {
            "id": "task-1",
            "owner_id": "anonymous",
            "status": "error",
            "mode": "generate",
            "model": "gpt-image-2",
            "n": 1,
            "quality": "auto",
            "size": "",
            "base_url": "",
            "conversation_id": CONVERSATION_ID,
            "error_code": "image_poll_timeout",
            "created_at": "2026-10-25 00:00:00",
            "updated_at": "2026-10-25 00:00:00",
        },
    }
    service.updates = []
    service.calls = []
    service._update_task = lambda key, persist=True, **updates: service.updates.append(
        {"key": key, **updates}
    )
    service._log_call = lambda *args, **kwargs: service.calls.append((args, kwargs))
    return service


def _run_resume(service: ImageTaskService) -> None:
    service._run_resume_poll(
        TASK_KEY,
        CONVERSATION_ID,
        0.05,
        {"id": "anonymous"},
        "generate",
        "gpt-image-2",
        "https://api.example.test",
        time.time(),
        time.perf_counter(),
    )


def _install_fake_backend(
    monkeypatch,
    *,
    profile: ProxyRuntimeProfile,
    failure_stage: str | None = None,
) -> list:
    instances: list = []

    class _FakeBackend:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            self.proxy_profile = profile
            self.closed = False
            instances.append(self)

        def _poll_image_results(self, conversation_id, extra_timeout_secs):
            if failure_stage == "poll":
                raise RuntimeError("poll failed")
            return ["file-1"], []

        def resolve_conversation_image_urls(self, *args, **kwargs):
            if failure_stage == "resolve":
                raise RuntimeError("resolve failed")
            return ["https://cdn.example.test/image.png"]

        def download_image_bytes(self, urls):
            if failure_stage == "download":
                raise RuntimeError("download failed")
            return [b"image-bytes"]

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(openai_backend_module, "OpenAIBackendAPI", _FakeBackend)
    return instances


@pytest.fixture(autouse=True)
def _reset_proxy_health():
    proxy_health.reset()
    yield
    proxy_health.reset()


def test_resume_poll_passes_reserve_egress_and_releases_on_success(monkeypatch) -> None:
    profile = _reserved_profile()
    proxy = _RecordingProxySettings()
    monkeypatch.setattr(image_task_module, "proxy_settings", proxy)
    monkeypatch.setattr(
        conversation_module,
        "format_image_result",
        lambda *args, **kwargs: {"data": [{"b64_json": "aW1n"}]},
    )
    monkeypatch.setattr(image_task_module, "auto_push_gallery_urls", lambda *args, **kwargs: None)
    instances = _install_fake_backend(monkeypatch, profile=profile)

    service = _make_service()
    _run_resume(service)

    backend = instances[0]
    assert backend.kwargs["reserve_image_egress"] is True
    assert proxy.acquired == [profile]
    assert proxy.released == [profile]
    assert backend.closed is True
    assert service.updates[-1]["status"] == "success"


@pytest.mark.parametrize("failure_stage", ["poll", "resolve", "download"])
def test_resume_poll_releases_egress_when_stage_fails(monkeypatch, failure_stage: str) -> None:
    profile = _reserved_profile()
    proxy = _RecordingProxySettings()
    monkeypatch.setattr(image_task_module, "proxy_settings", proxy)
    instances = _install_fake_backend(
        monkeypatch,
        profile=profile,
        failure_stage=failure_stage,
    )

    service = _make_service()
    _run_resume(service)

    backend = instances[0]
    assert backend.kwargs["reserve_image_egress"] is True
    assert proxy.acquired == [profile]
    assert proxy.released == [profile]
    assert backend.closed is True
    assert service.updates[-1]["status"] == "error"


def test_resume_poll_releases_constructor_reservation_when_acquire_fails(monkeypatch) -> None:
    profile = _reserved_profile()
    proxy = _RecordingProxySettings()
    proxy.acquire_error = RuntimeError("egress deadline")
    monkeypatch.setattr(image_task_module, "proxy_settings", proxy)
    instances = _install_fake_backend(monkeypatch, profile=profile)

    service = _make_service()
    _run_resume(service)

    backend = instances[0]
    assert backend.kwargs["reserve_image_egress"] is True
    assert proxy.acquired == []
    assert proxy.released == [profile]
    assert backend.closed is True
    assert service.updates[-1]["status"] == "error"


def test_resume_poll_releases_real_group_capacity_on_failure(monkeypatch) -> None:
    settings = _settings_with_group(limit=1)
    acquired: list[ProxyRuntimeProfile] = []
    released: list[ProxyRuntimeProfile] = []
    original_acquire = settings.acquire_image_egress
    original_release = settings.release_image_egress

    def acquire(profile, **kwargs):
        acquired.append(profile)
        return original_acquire(profile, **kwargs)

    def release(profile):
        released.append(profile)
        return original_release(profile)

    monkeypatch.setattr(settings, "acquire_image_egress", acquire)
    monkeypatch.setattr(settings, "release_image_egress", release)
    monkeypatch.setattr(image_task_module, "proxy_settings", settings)

    instances: list = []

    class _Backend:
        def __init__(self, **kwargs) -> None:
            assert kwargs["reserve_image_egress"] is True
            self.proxy_profile = settings.get_profile(
                upstream=True,
                reserve_image_egress=True,
                deadline_monotonic=time.monotonic() + 1.0,
            )
            self.closed = False
            instances.append(self)

        def _poll_image_results(self, *args, **kwargs):
            raise RuntimeError("poll failed")

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(openai_backend_module, "OpenAIBackendAPI", _Backend)

    service = _make_service()
    _run_resume(service)

    backend = instances[0]
    assert acquired == [backend.proxy_profile]
    assert released == [backend.proxy_profile]
    assert backend.closed is True
    # The lease is genuinely back: another reservation would block forever if
    # the resume worker had leaked the in-flight group capacity.
    second = settings.get_profile(
        upstream=True,
        reserve_image_egress=True,
        deadline_monotonic=time.monotonic() + 0.2,
    )
    assert second.image_egress_reserved is True
    settings.release_image_egress(second)
