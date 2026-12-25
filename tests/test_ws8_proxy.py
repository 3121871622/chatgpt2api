"""WS8 proxy hardening: routing priority, health, egress and URL guards.

The suite never touches a real proxy or the network: every store is an
in-memory configuration shim and every probe is a direct registry call.
"""

from __future__ import annotations

import copy
import time
from dataclasses import replace

import pytest

import services.proxy_management_service as proxy_management_module
import services.proxy_service as proxy_service_module
from services.proxy_health import ProxyHealthRegistry, proxy_health
from services.proxy_management_service import (
    ProxyManagementService,
    normalize_proxy_node_url,
    proxy_node_url_error,
)
from services.proxy_service import (
    ImageEgressDeadlineError,
    ProxyRuntimeProfile,
    ProxySettingsStore,
    sanitize_proxy_url,
)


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


def _node(
    node_id: str,
    url: str,
    *,
    enabled: bool = True,
    limit: int = 30,
    name: str = "",
) -> dict:
    return {
        "id": node_id,
        "name": name or node_id,
        "url": url,
        "enabled": enabled,
        "image_concurrency_limit": limit,
    }


def _group(
    group_id: str = "g1",
    *,
    nodes: list[dict] | None = None,
    strategy: str = "request_random",
    interval: float = 0.0,
    enabled: bool = True,
) -> dict:
    return {
        "id": group_id,
        "name": group_id,
        "strategy": strategy,
        "rotation_interval_minutes": interval,
        "enabled": enabled,
        "notes": "",
        "nodes": copy.deepcopy(nodes or []),
    }


def _settings(
    proxy: str,
    *,
    groups: list[dict] | None = None,
    fallback: str = "",
    account_groups: list[dict] | None = None,
    runtime: dict | None = None,
) -> ProxySettingsStore:
    main_store = _MemoryStore({
        "account_groups": copy.deepcopy(account_groups or []),
        "proxy_runtime": copy.deepcopy(runtime or {}),
    })
    proxy_store = _MemoryStore({
        "proxy": proxy,
        "fallback_proxy": fallback,
        "proxy_groups": copy.deepcopy(groups or []),
    })
    return ProxySettingsStore(config_store=main_store, proxy_repository=proxy_store)


def _management(
    proxy: str,
    *,
    groups: list[dict] | None = None,
    fallback: str = "",
    accounts: list[dict] | None = None,
    account_groups: list[dict] | None = None,
) -> ProxyManagementService:
    store = _MemoryStore({
        "proxy": proxy,
        "fallback_proxy": fallback,
        "proxy_groups": copy.deepcopy(groups or []),
    })
    return ProxyManagementService(
        store,
        account_provider=lambda: list(accounts or []),
        account_group_provider=lambda: list(account_groups or []),
    )


@pytest.fixture(autouse=True)
def _isolate_health_registry():
    proxy_health.reset()
    yield
    proxy_health.reset()


# --------------------------------------------------------------------------- #
# 1. global default vs account-level override
# --------------------------------------------------------------------------- #


def test_account_proxy_overrides_default_group_and_empty_inherits() -> None:
    groups = [
        _group("default", nodes=[_node("d1", "http://127.0.0.1:1111")]),
        _group("account", nodes=[_node("a1", "http://127.0.0.1:2222")]),
    ]
    settings = _settings("group:default", groups=groups)

    inherited = settings.get_profile(account={"proxy": ""}, upstream=True)
    assert inherited.proxy_source == "default_group"
    assert inherited.proxy_group_id == "default"
    assert inherited.proxy_node_id == "d1"

    overridden = settings.get_profile(account={"proxy": "group:account"}, upstream=True)
    assert overridden.proxy_source == "account_group"
    assert overridden.proxy_group_id == "account"
    assert overridden.proxy_node_id == "a1"

    custom = settings.get_profile(
        account={"proxy": "http://user:secret@127.0.0.1:8080"},
        upstream=True,
    )
    assert custom.proxy_source == "account"
    assert custom.proxy_url == "http://user:secret@127.0.0.1:8080"
    assert custom.egress_key.startswith("proxy:")
    assert custom.egress_mode == "proxy"

    forced_direct = settings.get_profile(account={"proxy": "direct"}, upstream=True)
    assert forced_direct.proxy_source == "account_direct"
    assert forced_direct.proxy_url == ""
    assert forced_direct.egress_mode == "direct"


def test_account_group_proxy_is_used_before_default_group() -> None:
    groups = [
        _group("default", nodes=[_node("d1", "http://127.0.0.1:1111")]),
        _group("account", nodes=[_node("a1", "http://127.0.0.1:2222")]),
    ]
    settings = _settings(
        "group:default",
        groups=groups,
        account_groups=[{"id": "ag1", "enabled": True, "proxy": "group:account"}],
    )
    profile = settings.get_profile(
        account={"proxy": "", "group_id": "ag1"},
        upstream=True,
    )
    assert profile.proxy_source.startswith("account_group")
    assert profile.proxy_group_id == "account"
    assert profile.proxy_node_id == "a1"


def test_account_update_empty_proxy_uses_reference_normalizer() -> None:
    from services.account_service import AccountService

    management = _management(
        "group:default",
        groups=[_group("default", nodes=[_node("d1", "http://127.0.0.1:1111")])],
    )
    service = object.__new__(AccountService)
    service._proxy_reference_mutation = management.mutate_assignment_references

    captured: dict = {}

    def mutation(updates: dict) -> dict:
        captured.update(updates)
        return updates

    cleared = AccountService._with_normalized_proxy_updates(
        service,
        {"proxy": ""},
        mutation,
    )
    assert cleared["proxy"] == ""
    assert captured["proxy"] == ""

    legacy = AccountService._with_normalized_proxy_updates(
        service,
        {"proxy_group_id": "default"},
        mutation,
    )
    assert legacy["proxy"] == "group:default"


def test_cleared_account_proxy_normalizes_to_inherit() -> None:
    management = _management(
        "group:default",
        groups=[_group("default", nodes=[_node("d1", "http://127.0.0.1:1111")])],
    )
    assert management.normalize_assignment_reference("") == ""
    assert management.normalize_assignment_reference(None) == ""
    assert management.normalize_assignment_reference("global") == ""

    settings = _settings(
        "group:default",
        groups=[_group("default", nodes=[_node("d1", "http://127.0.0.1:1111")])],
    )
    for stored in ("", "global"):
        profile = settings.get_profile(account={"proxy": stored}, upstream=True)
        assert profile.proxy_source == "default_group"
        assert profile.proxy_node_id == "d1"


def test_unavailable_account_group_proxy_falls_back_to_global_default() -> None:
    groups = [
        _group("default", nodes=[_node("d1", "http://127.0.0.1:1111")]),
        _group("account", nodes=[_node("a1", "http://127.0.0.1:2222")]),
    ]
    settings = _settings(
        "group:default",
        groups=groups,
        account_groups=[{"id": "ag1", "enabled": True, "proxy": "group:account"}],
    )
    for _ in range(3):
        proxy_health.report_failure("group:account:a1", "boom")

    profile = settings.get_profile(
        account={"proxy": "", "group_id": "ag1"},
        upstream=True,
    )
    assert profile.proxy_source == "default_group"
    assert profile.proxy_node_id == "d1"


# --------------------------------------------------------------------------- #
# 2. health probe / node removal / recovery / group polling
# --------------------------------------------------------------------------- #


def test_round_robin_strategy_cycles_group_nodes_in_order() -> None:
    settings = _settings(
        "group:g1",
        groups=[_group(
            "g1",
            strategy="round_robin",
            nodes=[
                _node("a", "http://127.0.0.1:1111"),
                _node("b", "http://127.0.0.1:2222"),
                _node("c", "http://127.0.0.1:3333"),
            ],
        )],
    )
    picks = [
        settings.get_profile(upstream=True).proxy_node_id
        for _ in range(5)
    ]
    assert picks == ["a", "b", "c", "a", "b"]


def test_request_random_strategy_applies_to_text_egress(monkeypatch) -> None:
    settings = _settings(
        "group:g1",
        groups=[_group(
            "g1",
            nodes=[
                _node("a", "http://127.0.0.1:1111"),
                _node("b", "http://127.0.0.1:2222"),
                _node("c", "http://127.0.0.1:3333"),
            ],
        )],
    )
    seen: list[int] = []

    def choose(candidates):
        items = list(candidates)
        seen.append(len(items))
        return items[-1]

    monkeypatch.setattr(proxy_service_module.random, "choice", choose)
    profile = settings.get_profile(upstream=True)
    assert profile.proxy_node_id == "c"
    assert seen == [3]


def test_round_robin_skips_nodes_removed_by_health(monkeypatch) -> None:
    clock = [1_000.0]
    registry = ProxyHealthRegistry(clock=lambda: clock[0])
    monkeypatch.setattr(proxy_service_module, "proxy_health", registry)
    settings = _settings(
        "group:g1",
        groups=[_group(
            "g1",
            strategy="round_robin",
            nodes=[
                _node("a", "http://127.0.0.1:1111"),
                _node("b", "http://127.0.0.1:2222"),
                _node("c", "http://127.0.0.1:3333"),
            ],
        )],
    )
    for _ in range(3):
        registry.report_failure("group:g1:b", "boom")

    picks = [
        settings.get_profile(upstream=True).proxy_node_id
        for _ in range(4)
    ]
    assert picks == ["a", "c", "a", "c"]


def test_time_window_strategy_pins_node_until_rotation(monkeypatch) -> None:
    now = [1_700_000_000.0]
    monkeypatch.setattr(proxy_service_module.time, "time", lambda: now[0])
    settings = _settings(
        "group:g1",
        groups=[_group(
            "g1",
            strategy="time_window",
            interval=60.0,
            nodes=[
                _node("a", "http://127.0.0.1:1111"),
                _node("b", "http://127.0.0.1:2222"),
                _node("c", "http://127.0.0.1:3333"),
            ],
        )],
    )
    first = settings.get_profile(upstream=True).proxy_node_id
    assert all(
        settings.get_profile(upstream=True).proxy_node_id == first
        for _ in range(3)
    )
    now[0] += 3_600.0
    rotated = settings.get_profile(upstream=True).proxy_node_id
    assert rotated != first


def test_failed_group_node_is_removed_and_recovers_after_cooldown(monkeypatch) -> None:
    clock = [1_000.0]
    registry = ProxyHealthRegistry(clock=lambda: clock[0])
    monkeypatch.setattr(proxy_service_module, "proxy_health", registry)
    settings = _settings(
        "group:g1",
        groups=[_group("g1", nodes=[_node("only", "http://127.0.0.1:1111")])],
    )
    assert settings.get_profile(upstream=True).proxy_node_id == "only"

    for _ in range(3):
        registry.report_failure("group:g1:only", "boom")
    degraded = settings.get_profile(upstream=True)
    assert degraded.proxy_url == ""
    assert degraded.egress_mode == "direct"
    assert degraded.egress_label == "direct (proxy group degraded)"
    assert degraded.proxy_source.endswith("_group_degraded_direct")

    clock[0] += 61.0
    recovered = settings.get_profile(upstream=True)
    assert recovered.proxy_source == "default_group"
    assert recovered.proxy_node_id == "only"
    assert recovered.proxy_url == "http://127.0.0.1:1111"


def test_disabled_or_missing_default_group_degrades_to_direct() -> None:
    cases = [
        ("group:missing", []),
        ("group:g1", [_group("g1", enabled=False, nodes=[_node("a", "http://127.0.0.1:1")])]),
        ("group:g1", [_group("g1", nodes=[])] ),
    ]
    for proxy, groups in cases:
        profile = _settings(proxy, groups=groups).get_profile(upstream=True)
        assert profile.proxy_url == ""
        assert profile.egress_mode == "direct"
        assert profile.egress_key == "direct"
        assert profile.proxy_source.endswith(("_group_unavailable_direct", "_group_degraded_direct"))


def test_active_probe_removes_and_restores_a_group_node(monkeypatch) -> None:
    clock = [1_000.0]
    registry = ProxyHealthRegistry(failure_threshold=1, clock=lambda: clock[0])
    monkeypatch.setattr(proxy_service_module, "proxy_health", registry)
    settings = _settings(
        "group:g1",
        groups=[_group("g1", nodes=[_node("only", "http://127.0.0.1:1111")])],
    )
    healthy = [False]

    def probe(url: str) -> dict:
        return {"ok": healthy[0], "error": "" if healthy[0] else "probe failed"}

    monkeypatch.setattr(proxy_service_module, "test_proxy", probe)
    result = settings.probe_all_egress()
    assert result["probed"] == 1
    assert registry.is_available("group:g1:only") is False
    degraded = settings.get_profile(upstream=True)
    assert degraded.egress_mode == "direct"

    healthy[0] = True
    settings.probe_all_egress()
    recovered = settings.get_profile(upstream=True)
    assert recovered.proxy_node_id == "only"
    assert recovered.proxy_url == "http://127.0.0.1:1111"


def test_probe_and_selection_health_keys_align_for_unidentified_nodes(monkeypatch) -> None:
    clock = [1_000.0]
    registry = ProxyHealthRegistry(clock=lambda: clock[0])
    monkeypatch.setattr(proxy_service_module, "proxy_health", registry)
    settings = _settings(
        "group:g1",
        groups=[_group("g1", nodes=[
            {"url": "http://127.0.0.1:1111", "enabled": False},
            {"url": "http://127.0.0.1:2222", "enabled": True},
        ])],
    )
    targets = settings.proxy_group_probe_targets()
    assert targets == [("group:g1:node-2", "http://127.0.0.1:2222", "node-2")]

    for _ in range(3):
        registry.report_failure(targets[0][0], "boom")
    profile = settings.get_profile(upstream=True)
    assert profile.proxy_url == ""
    assert profile.egress_mode == "direct"


# --------------------------------------------------------------------------- #
# 3. image egress concurrency / direct fallback
# --------------------------------------------------------------------------- #


def test_group_image_egress_limit_blocks_until_release() -> None:
    settings = _settings(
        "group:g1",
        groups=[_group("g1", nodes=[_node("a", "http://127.0.0.1:1111", limit=1)])],
    )
    first = settings.get_profile(
        upstream=True,
        reserve_image_egress=True,
        deadline_monotonic=time.monotonic() + 1.0,
    )
    assert first.image_egress_reserved is True
    assert settings.acquire_image_egress(first) >= 0

    with pytest.raises(ImageEgressDeadlineError):
        settings.get_profile(
            upstream=True,
            reserve_image_egress=True,
            deadline_monotonic=time.monotonic() + 0.05,
        )

    settings.release_image_egress(first)
    second = settings.get_profile(
        upstream=True,
        reserve_image_egress=True,
        deadline_monotonic=time.monotonic() + 1.0,
    )
    assert second.proxy_node_id == "a"
    settings.release_image_egress(second)


def test_image_egress_acquire_release_is_balanced() -> None:
    settings = _settings("direct")
    profile = ProxyRuntimeProfile(
        proxy_url="http://127.0.0.1:1111",
        proxy_source="unit",
        egress_key="proxy:http://127.0.0.1:1111",
        image_concurrency_limit=1,
    )
    settings.acquire_image_egress(profile)
    with pytest.raises(ImageEgressDeadlineError):
        settings.acquire_image_egress(
            profile,
            deadline_monotonic=time.monotonic() + 0.05,
        )
    settings.release_image_egress(profile)
    settings.release_image_egress(profile)  # a duplicate release must not underflow
    settings.acquire_image_egress(
        profile,
        deadline_monotonic=time.monotonic() + 0.05,
    )
    settings.release_image_egress(profile)


def test_reserved_image_egress_release_survives_limit_normalization() -> None:
    settings = _settings(
        "group:g1",
        groups=[_group("g1", nodes=[_node("a", "http://127.0.0.1:1111", limit=1)])],
    )
    first = settings.get_profile(
        upstream=True,
        reserve_image_egress=True,
        deadline_monotonic=time.monotonic() + 1.0,
    )
    settings.release_image_egress(replace(first, image_concurrency_limit=0))
    settings.release_image_egress(replace(first, image_concurrency_limit=0))
    second = settings.get_profile(
        upstream=True,
        reserve_image_egress=True,
        deadline_monotonic=time.monotonic() + 0.2,
    )
    assert second.proxy_node_id == "a"
    settings.release_image_egress(second)


def test_all_group_nodes_down_uses_direct_for_image_egress() -> None:
    settings = _settings(
        "group:g1",
        groups=[_group("g1", nodes=[_node("a", "http://127.0.0.1:1111", limit=1)])],
    )
    for _ in range(3):
        proxy_health.report_failure("group:g1:a", "boom")

    profile = settings.get_profile(upstream=True, reserve_image_egress=True)
    assert profile.proxy_url == ""
    assert profile.proxy_source == "default_group_degraded_direct"
    assert profile.egress_key == "direct"
    assert profile.egress_mode == "direct"
    assert profile.image_concurrency_limit == 0
    assert profile.image_egress_reserved is False
    assert settings.acquire_image_egress(profile) == 0


def test_fallback_profile_degrades_to_direct_when_group_is_down() -> None:
    groups = [
        _group("primary", nodes=[_node("p1", "http://127.0.0.1:1111")]),
        _group("backup", nodes=[_node("b1", "http://127.0.0.1:2222", limit=1)]),
    ]
    settings = _settings("group:primary", groups=groups, fallback="group:backup")
    for _ in range(3):
        proxy_health.report_failure("group:backup:b1", "boom")

    profile = settings.get_fallback_profile(upstream=True, reserve_image_egress=True)
    assert profile is not None
    assert profile.proxy_url == ""
    assert profile.egress_key == "direct"
    assert profile.proxy_source.startswith("fallback_")
    assert profile.image_egress_reserved is False


# --------------------------------------------------------------------------- #
# 4. proxy URL validation (socks5h/http, SSRF and hanging config)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://127.0.0.1:7890", "http://127.0.0.1:7890"),
        ("http://10.0.0.7:8080", "http://10.0.0.7:8080"),
        ("socks5://proxy.example.com:1080", "socks5h://proxy.example.com:1080"),
        (
            "SOCKS5://user:p%40ss@Example.com:1080",
            "socks5h://user:p%40ss@Example.com:1080",
        ),
        ("socks5h://[::1]:1080", "socks5h://[::1]:1080"),
        ("https://proxy.example.com:443", "https://proxy.example.com:443"),
        ("127.0.0.1:7890", "http://127.0.0.1:7890"),
    ],
)
def test_sanitize_proxy_url_accepts_and_normalizes(value: str, expected: str) -> None:
    assert sanitize_proxy_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "ftp://proxy.example.com:21",
        "file:///etc/passwd",
        "http://",
        "http://proxy.example.com:0",
        "http://proxy.example.com:99999",
        "http://proxy.example.com/path",
        "http://proxy.example.com?x=1",
        "http://proxy.example.com#fragment",
        "http://169.254.169.254/latest/meta-data/",
        "http://169%2e254%2e169%2e254:80",
        "http://169。254。169。254:80",
        "http://2852039166:80",
        "http://0xA9FEA9FE:80",
        "http://0251.0376.0251.0376:80",
        "http://[::ffff:169.254.169.254]:80",
        "http://[fd00:ec2::254]:80",
        "http://100.100.100.200:80",
        "http://metadata.google.internal:80",
        "http://:pass@proxy.example.com:8080",
        "http://proxy.example.com:8080 extra",
        "http://proxy.example.com:8080\x00",
        "http://proxy.example.com:8080,http://evil:1",
        "http://proxy.example.com:8080\\@evil:8080",
        "http://" + ("a" * 3000) + ":8080",
    ],
)
def test_sanitize_proxy_url_rejects_unsafe_values(value: str) -> None:
    assert sanitize_proxy_url(value) == ""


def test_management_validation_rejects_ssrf_and_canonicalizes_socks() -> None:
    assert normalize_proxy_node_url("socks5://u:p@proxy.example.com:1080") == (
        "socks5h://u:p@proxy.example.com:1080"
    )
    assert normalize_proxy_node_url("http://proxy.example.com:8080/") == (
        "http://proxy.example.com:8080"
    )
    for value in (
        "http://169.254.169.254:80",
        "http://169。254。169。254:80",
        "http://[::ffff:169.254.169.254]:80",
        "http://proxy.example.com:8080/path",
        "ftp://proxy.example.com:21",
        "http://:pass@proxy.example.com:8080",
    ):
        with pytest.raises(ValueError):
            normalize_proxy_node_url(value)
    assert "metadata endpoint" in proxy_node_url_error("http://169.254.169.254:80")

    management = _management("direct")
    result = management.import_nodes("http://169.254.169.254:80\n")
    assert result.added_count == 0
    assert result.invalid_items[0].reason == "代理地址不能指向云元数据地址"


def test_probe_rejects_invalid_url_before_creating_a_session(monkeypatch) -> None:
    def _unexpected_session(*args, **kwargs):
        raise AssertionError("invalid proxy URLs must not create a network session")

    monkeypatch.setattr(proxy_service_module, "Session", _unexpected_session)
    for value in (
        "ftp://evil.example.com:21",
        "http://169.254.169.254:80",
        "http://proxy.example.com:8080/path",
    ):
        result = proxy_service_module.test_proxy(value)
        assert result["ok"] is False
        assert result["error"] == "invalid proxy url"


def test_runtime_ignores_invalid_default_and_account_proxy() -> None:
    invalid_default = _settings("ftp://evil.example.com:21")
    profile = invalid_default.get_profile(upstream=True)
    assert profile.proxy_source == "default_invalid"
    assert profile.proxy_url == ""
    assert profile.egress_key == "direct"
    assert profile.egress_mode == "direct"

    management = _management("ftp://evil.example.com:21")
    view = management.view()
    assert view.effective_default.available is False
    assert view.effective_default.has_proxy is False

    settings = _settings(
        "group:default",
        groups=[_group("default", nodes=[_node("d1", "http://127.0.0.1:1111")])],
    )
    profile = settings.get_profile(account={"proxy": "ftp://evil:21"}, upstream=True)
    assert profile.proxy_source == "default_group"
    assert profile.proxy_node_id == "d1"


def test_invalid_group_node_url_is_skipped() -> None:
    settings = _settings(
        "group:g1",
        groups=[_group("g1", nodes=[
            _node("bad", "ftp://evil.example.com:21"),
            _node("good", "http://127.0.0.1:2222"),
        ])],
    )
    picks = {
        settings.get_profile(upstream=True).proxy_node_id
        for _ in range(10)
    }
    assert picks == {"good"}
    assert settings.proxy_group_probe_targets() == [
        ("group:g1:good", "http://127.0.0.1:2222", "good")
    ]

    only_invalid = _settings(
        "group:g1",
        groups=[_group("g1", nodes=[_node("bad", "ftp://evil.example.com:21")])],
    )
    profile = only_invalid.get_profile(upstream=True)
    assert profile.proxy_url == ""
    assert profile.egress_mode == "direct"

    management = _management(
        "group:g1",
        groups=[_group("g1", nodes=[_node("bad", "ftp://evil.example.com:21")])],
    )
    view = management.view()
    assert view.effective_default.available is False
    assert view.effective_default.has_proxy is False


# --------------------------------------------------------------------------- #
# management projection of live health
# --------------------------------------------------------------------------- #


def test_management_view_projects_live_health_and_availability(monkeypatch) -> None:
    clock = [1_000.0]
    registry = ProxyHealthRegistry(clock=lambda: clock[0])
    monkeypatch.setattr(proxy_management_module, "proxy_health", registry)
    management = _management(
        "group:g1",
        groups=[_group("g1", nodes=[_node("a", "http://127.0.0.1:1111")])],
    )

    view = management.view()
    assert view.groups[0].nodes[0].health.state == "unknown"
    assert view.groups[0].health.state == "unknown"
    assert view.effective_default.available is True

    registry.report_success("group:g1:a", latency_ms=42.4)
    view = management.view()
    assert view.groups[0].nodes[0].health.state == "healthy"
    assert view.groups[0].nodes[0].health.latency_ms == 42
    assert view.groups[0].nodes[0].health.checked_at is not None
    assert view.groups[0].health.state == "healthy"
    assert view.effective_default.available is True

    for _ in range(3):
        registry.report_failure("group:g1:a", "boom")
    view = management.view()
    assert view.groups[0].nodes[0].health.state == "unhealthy"
    assert view.groups[0].nodes[0].health.error == "boom"
    assert view.groups[0].health.state == "unhealthy"
    assert view.effective_default.available is False

    clock[0] += 61.0
    view = management.view()
    assert view.groups[0].nodes[0].health.state == "healthy"
    assert view.effective_default.available is True
