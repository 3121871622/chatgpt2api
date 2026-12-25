from __future__ import annotations

from services.upstream_diagnostics import _build_advice


def _dns(host: str, ipv4: list[str], ipv6: list[str] | None = None) -> dict:
    return {"host": host, "ok": True, "ipv4": ipv4, "ipv6": ipv6 or []}


def test_poisoned_dns_and_direct_failure_are_reported() -> None:
    resolves = [
        _dns("chatgpt.com", ["69.63.184.14"], ["2a03:2880::1"]),
        _dns("auth.openai.com", ["104.18.41.241"]),
    ]
    direct = [
        {"host": "chatgpt.com", "ok": False, "error": "Network is unreachable"},
        {"host": "auth.openai.com", "ok": True, "tcp_ms": 200},
    ]
    advice = _build_advice(resolves, direct, {"has_proxy": True, "available": True})
    text = " ".join(advice)
    assert "疑似 DNS 被污染" in text
    assert "直连 chatgpt.com 失败" in text
    assert "已配置代理组" in text


def test_healthy_direct_reports_normal() -> None:
    resolves = [_dns("chatgpt.com", ["104.18.32.47"])]
    direct = [{"host": "chatgpt.com", "ok": True, "tcp_ms": 30}]
    advice = _build_advice(resolves, direct, {"has_proxy": False})
    assert advice == ["上游连通性正常"]


def test_direct_failure_without_proxy_suggests_proxy() -> None:
    resolves = [_dns("chatgpt.com", ["104.18.32.47"])]
    direct = [{"host": "chatgpt.com", "ok": False, "error": "timed out"}]
    advice = _build_advice(resolves, direct, {"has_proxy": False})
    assert any("请配置可用代理组" in item for item in advice)
