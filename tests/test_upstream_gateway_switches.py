"""Tests for services/upstream_gateway_client.py switches.

Regression guard for the 1.9.9 incident: the Go upstream proxy must stay
disabled unless explicitly opted in, so a misconfigured deployment can never
replace the proven Python poll path again.
"""
from __future__ import annotations

import pytest

import services.upstream_gateway_client as ugw


def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "UPSTREAM_GATEWAY_URL",
        "UPSTREAM_GATEWAY_TOKEN",
        "UPSTREAM_GATEWAY_STREAM",
        "UPSTREAM_GATEWAY_POLL",
    ):
        monkeypatch.delenv(key, raising=False)
    ugw._session = None


def test_is_enabled_false_without_config(monkeypatch):
    _clean(monkeypatch)
    assert ugw.is_enabled() is False


def test_stream_disabled_by_default_even_when_configured(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("UPSTREAM_GATEWAY_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("UPSTREAM_GATEWAY_TOKEN", "tok-1234567890abcdef")
    assert ugw.is_enabled() is True
    assert ugw.stream_enabled() is False


def test_poll_disabled_by_default_even_when_configured(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("UPSTREAM_GATEWAY_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("UPSTREAM_GATEWAY_TOKEN", "tok-1234567890abcdef")
    assert ugw.poll_enabled() is False


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_poll_switch_accepts_truthy_values(monkeypatch, value):
    _clean(monkeypatch)
    monkeypatch.setenv("UPSTREAM_GATEWAY_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("UPSTREAM_GATEWAY_TOKEN", "tok-1234567890abcdef")
    monkeypatch.setenv("UPSTREAM_GATEWAY_POLL", value)
    assert ugw.poll_enabled() is True


@pytest.mark.parametrize("value", ["0", "", "false", "no", "off", "anything"])
def test_poll_switch_rejects_other_values(monkeypatch, value):
    _clean(monkeypatch)
    monkeypatch.setenv("UPSTREAM_GATEWAY_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("UPSTREAM_GATEWAY_TOKEN", "tok-1234567890abcdef")
    monkeypatch.setenv("UPSTREAM_GATEWAY_POLL", value)
    assert ugw.poll_enabled() is False


def test_star_switch_requires_both_config_and_optin(monkeypatch):
    _clean(monkeypatch)
    # switch on but no gateway configured -> still off
    monkeypatch.setenv("UPSTREAM_GATEWAY_POLL", "1")
    monkeypatch.setenv("UPSTREAM_GATEWAY_STREAM", "1")
    assert ugw.stream_enabled() is False
    assert ugw.poll_enabled() is False


def test_poll_returns_none_when_disabled(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("UPSTREAM_GATEWAY_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("UPSTREAM_GATEWAY_TOKEN", "tok-1234567890abcdef")
    # UPSTREAM_GATEWAY_POLL not set -> must not perform any HTTP call
    assert ugw.poll_image_ids(url="http://x/y", headers={}) is None


def test_stream_returns_none_when_disabled(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("UPSTREAM_GATEWAY_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("UPSTREAM_GATEWAY_TOKEN", "tok-1234567890abcdef")
    assert ugw.stream_conversation(url="http://x/y", headers={}, body={}) is None
