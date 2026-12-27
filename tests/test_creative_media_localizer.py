"""Third-party creative media localization tests (all HTTP is mocked)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import socket
import urllib.error
import urllib.request
from email.message import Message
from types import SimpleNamespace

import pytest
from PIL import Image

import services.creative_media_localizer as media_localizer
from services.creative_media_localizer import (
    CreativeMediaError,
    decode_base64_image,
    decode_data_uri,
    fetch_remote_image,
    inspect_image_bytes,
    normalize_generated_media,
    sniff_image_type,
    validate_remote_url,
)
from services.image_storage_service import StoredImage

# 93.184.216.34 is a public (global) literal: validation never needs DNS.
PUBLIC_URL = "https://93.184.216.34/seedream.png?se=2026&sig=TOP-SECRET-SIG"
PUBLIC_URL_2 = "https://93.184.216.34/final.png"


def _image(fmt: str = "PNG", size: tuple[int, int] = (3, 2)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, format=fmt)
    return buffer.getvalue()


PNG = _image("PNG")


class _FakeResponse:
    def __init__(
        self,
        body: bytes = b"",
        *,
        status: int = 200,
        content_type: str | None = "image/png",
        content_length: int | None = None,
    ) -> None:
        self._body = body
        self.status = status
        self.headers = Message()
        if content_type is not None:
            self.headers["Content-Type"] = content_type
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)
        self.closed = False

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            data, self._body = self._body, b""
            return data
        data, self._body = self._body[:n], self._body[n:]
        return data

    def close(self) -> None:
        self.closed = True


def _http_error(url: str, code: int, *, location: str | None = None) -> urllib.error.HTTPError:
    headers = Message()
    if location is not None:
        headers["Location"] = location
    return urllib.error.HTTPError(url, code, "error", headers, io.BytesIO(b""))


def _install_fake_store(tmp_path, monkeypatch) -> SimpleNamespace:
    """Write bytes under tmp_path and return local `/images/` URLs."""
    root = tmp_path / "images"
    saved: list[dict[str, object]] = []

    def save(data: bytes, base_url: str | None = None) -> StoredImage:
        rel = f"2026/12/27/{len(saved) + 1:02d}.png"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        url = f"{(base_url or 'https://free.example.test').rstrip('/')}/images/{rel}"
        saved.append({"rel": rel, "url": url, "data": data, "path": path})
        return StoredImage(rel=rel, url=url, storage="local", size=len(data))

    monkeypatch.setattr(
        media_localizer,
        "image_storage_service",
        SimpleNamespace(save=save),
    )
    audit_file = tmp_path / "creative_media_audit.jsonl"
    monkeypatch.setattr(media_localizer, "_MEDIA_AUDIT_FILE", audit_file)
    return SimpleNamespace(saved=saved, root=root, audit_file=audit_file)


# ---------------------------------------------------------------------------
# SSRF guard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x.png",
        "http://127.1.2.3:8080/x.png",
        "http://10.0.0.8/x.png",
        "http://172.16.5.4/x.png",
        "http://192.168.1.20/x.png",
        "http://169.254.169.254/latest/meta-data",
        "http://100.64.0.1/x.png",
        "http://0.0.0.0/x.png",
        "http://224.0.0.1/x.png",
        "http://255.255.255.255/x.png",
        "http://192.0.2.10/x.png",
        "http://198.18.0.1/x.png",
        "http://[::1]/x.png",
        "http://[fe80::1]/x.png",
        "http://[fc00::1]/x.png",
        "http://[::ffff:127.0.0.1]/x.png",
        "file:///etc/passwd",
        "ftp://93.184.216.34/x.png",
        "gopher://93.184.216.34/_x",
        "data:image/png;base64,AAAA",
        "https://user:pass@93.184.216.34/x.png",
        "//93.184.216.34/x.png",
        "",
        "https://93.184.216.34/" + "a" * 9000,
    ],
)
def test_validate_remote_url_blocks_non_public_or_non_http_targets(url: str) -> None:
    with pytest.raises(CreativeMediaError) as info:
        validate_remote_url(url)
    assert info.value.status_code == 502
    assert info.value.detail["code"] == "upstream_media_fetch_failed"


def test_validate_remote_url_accepts_public_literal() -> None:
    assert validate_remote_url(f"  {PUBLIC_URL}  ") == PUBLIC_URL
    assert validate_remote_url("http://93.184.216.34:8080/x.png") == "http://93.184.216.34:8080/x.png"


def test_validate_remote_url_rejects_hostname_resolving_to_private(monkeypatch) -> None:
    answers = {
        "cdn.example.test": ["93.184.216.34"],
        "private.example.test": ["10.0.0.7"],
        "rebind.example.test": ["93.184.216.34", "127.0.0.1"],
        "v6.example.test": ["::1"],
        "bad.example.test": [],
    }
    calls: list[str] = []

    def fake_getaddrinfo(host, port, *args, **kwargs):
        calls.append(str(host))
        if host not in answers or not answers[host]:
            raise socket.gaierror("no such host")
        infos = []
        for address in answers[host]:
            if ":" in address:
                infos.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, port, 0, 0)))
            else:
                infos.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)))
        return infos

    monkeypatch.setattr(media_localizer.socket, "getaddrinfo", fake_getaddrinfo)
    assert validate_remote_url("https://cdn.example.test/x.png") == "https://cdn.example.test/x.png"
    for host in ("private.example.test", "rebind.example.test", "v6.example.test", "bad.example.test"):
        with pytest.raises(CreativeMediaError) as info:
            validate_remote_url(f"https://{host}/x.png")
        assert info.value.detail["code"] == "upstream_media_fetch_failed"
    assert "cdn.example.test" in calls


# ---------------------------------------------------------------------------
# Fetch: mocked opener, redirect re-validation, limits, timeouts
# ---------------------------------------------------------------------------


def test_fetch_remote_image_success_and_request_shape(monkeypatch) -> None:
    captured: list[tuple[urllib.request.Request, float]] = []

    def fake_open(request, *, timeout):
        captured.append((request, timeout))
        return _FakeResponse(PNG, content_type="image/png", content_length=len(PNG))

    monkeypatch.setattr(media_localizer, "_open_url", fake_open)
    data, declared = fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert data == PNG
    assert declared == "image/png"
    request, timeout = captured[0]
    assert request.full_url == PUBLIC_URL
    assert request.get_method() == "GET"
    assert request.get_header("Accept-encoding") == "identity"
    assert 0 < timeout <= 5


def test_fetch_remote_image_revalidates_redirects_and_blocks_private_hop(monkeypatch) -> None:
    calls: list[str] = []

    def fake_open(request, *, timeout):
        calls.append(request.full_url)
        if request.full_url == PUBLIC_URL:
            raise _http_error(request.full_url, 302, location=PUBLIC_URL_2)
        return _FakeResponse(PNG, content_length=len(PNG))

    monkeypatch.setattr(media_localizer, "_open_url", fake_open)
    data, declared = fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert data == PNG and declared == "image/png"
    assert calls == [PUBLIC_URL, PUBLIC_URL_2]

    # Redirecting to the cloud metadata address must fail before any request
    # is made to that address.
    calls.clear()

    def metadata_redirect(request, *, timeout):
        calls.append(request.full_url)
        raise _http_error(request.full_url, 302, location="http://169.254.169.254/latest/meta-data")

    monkeypatch.setattr(media_localizer, "_open_url", metadata_redirect)
    with pytest.raises(CreativeMediaError) as info:
        fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert info.value.detail["code"] == "upstream_media_fetch_failed"
    assert calls == [PUBLIC_URL]


def test_fetch_remote_image_rejects_too_many_redirects(monkeypatch) -> None:
    count = 0

    def fake_open(request, *, timeout):
        nonlocal count
        count += 1
        raise _http_error(request.full_url, 302, location=f"https://93.184.216.34/hop{count}.png")

    monkeypatch.setattr(media_localizer, "_open_url", fake_open)
    with pytest.raises(CreativeMediaError) as info:
        fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert info.value.detail["code"] == "upstream_media_fetch_failed"
    assert count == media_localizer.MAX_REDIRECTS + 1


@pytest.mark.parametrize("error", [TimeoutError("timed out"), socket.timeout("timed out")])
def test_fetch_remote_image_timeout_is_structured(monkeypatch, error) -> None:
    def fake_open(request, *, timeout):
        raise error

    monkeypatch.setattr(media_localizer, "_open_url", fake_open)
    with pytest.raises(CreativeMediaError) as info:
        fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert info.value.status_code == 504
    assert info.value.detail["code"] == "upstream_media_timeout"


def test_fetch_remote_image_urlerror_timeout_is_structured(monkeypatch) -> None:
    def fake_open(request, *, timeout):
        raise urllib.error.URLError(TimeoutError("timed out"))

    monkeypatch.setattr(media_localizer, "_open_url", fake_open)
    with pytest.raises(CreativeMediaError) as info:
        fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert info.value.detail["code"] == "upstream_media_timeout"


def test_fetch_remote_image_http_error_and_unreachable_are_fetch_failed(monkeypatch) -> None:
    def fake_open(request, *, timeout):
        raise _http_error(request.full_url, 404)

    monkeypatch.setattr(media_localizer, "_open_url", fake_open)
    with pytest.raises(CreativeMediaError) as info:
        fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert info.value.detail["code"] == "upstream_media_fetch_failed"

    def unreachable(request, *, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(media_localizer, "_open_url", unreachable)
    with pytest.raises(CreativeMediaError) as info:
        fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert info.value.status_code == 502
    assert info.value.detail["code"] == "upstream_media_fetch_failed"


def test_fetch_remote_image_too_large_by_content_length_and_stream(monkeypatch) -> None:
    monkeypatch.setattr(
        media_localizer,
        "_open_url",
        lambda request, *, timeout: _FakeResponse(PNG, content_length=10_000),
    )
    with pytest.raises(CreativeMediaError) as info:
        fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=100)
    assert info.value.detail["code"] == "upstream_media_too_large"

    # No Content-Length: the streaming cap has to stop the download.
    monkeypatch.setattr(
        media_localizer,
        "_open_url",
        lambda request, *, timeout: _FakeResponse(b"x" * 500, content_length=None),
    )
    with pytest.raises(CreativeMediaError) as info:
        fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=100)
    assert info.value.detail["code"] == "upstream_media_too_large"


def test_fetch_remote_image_rejects_non_image_declared_type(monkeypatch) -> None:
    monkeypatch.setattr(
        media_localizer,
        "_open_url",
        lambda request, *, timeout: _FakeResponse(b"<html>hi</html>", content_type="text/html"),
    )
    data, declared = fetch_remote_image(PUBLIC_URL, timeout=5, max_bytes=1024)
    assert declared == "text/html"
    with pytest.raises(CreativeMediaError) as info:
        inspect_image_bytes(data, declared)
    assert info.value.detail["code"] == "upstream_media_unsupported_type"


# ---------------------------------------------------------------------------
# Type sniffing / decoding
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP", "GIF"])
def test_inspect_image_bytes_accepts_allowed_formats(fmt: str) -> None:
    data = _image(fmt, (4, 3))
    content_type, width, height = inspect_image_bytes(data, None)
    assert content_type == {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}[fmt]
    assert (width, height) == (4, 3)
    assert sniff_image_type(data) == content_type


def test_inspect_image_bytes_rejects_magic_mismatch_and_corruption() -> None:
    assert inspect_image_bytes(PNG, "image/png") == ("image/png", 3, 2)
    assert inspect_image_bytes(PNG, "application/octet-stream") == ("image/png", 3, 2)
    assert inspect_image_bytes(PNG, None) == ("image/png", 3, 2)
    assert inspect_image_bytes(_image("JPEG"), "image/jpg") == ("image/jpeg", 3, 2)
    for data, declared in (
        (b"<html>not an image</html>", "text/html"),
        (b"<html>not an image</html>", "image/png"),
        (b"GIF89a" + b"garbage", "image/gif"),
        (PNG[:16], "image/png"),
        (b"", "image/png"),
    ):
        with pytest.raises(CreativeMediaError) as info:
            inspect_image_bytes(data, declared)
        assert info.value.detail["code"] in {
            "upstream_media_unsupported_type",
            "upstream_media_fetch_failed",
        }
    with pytest.raises(CreativeMediaError) as info:
        inspect_image_bytes(PNG, "image/svg+xml")
    assert info.value.detail["code"] == "upstream_media_unsupported_type"


def test_decode_data_uri_and_base64_image() -> None:
    uri = "data:image/png;base64," + base64.b64encode(PNG).decode()
    data, declared = decode_data_uri(uri)
    assert data == PNG and declared == "image/png"
    # url-encoded padding and whitespace are tolerated
    encoded = base64.b64encode(PNG).decode().replace("+", "%2B").replace("/", "%2F")
    data, declared = decode_data_uri("data:image/png;base64," + encoded[:10] + "\n" + encoded[10:])
    assert data == PNG and declared == "image/png"
    # no declared media type: the magic bytes still decide
    data, declared = decode_data_uri("data:;base64," + base64.b64encode(PNG).decode())
    assert data == PNG and declared == ""

    with pytest.raises(CreativeMediaError) as info:
        decode_data_uri("data:text/html;base64," + base64.b64encode(b"<html>").decode())
    assert info.value.detail["code"] == "upstream_media_unsupported_type"
    with pytest.raises(CreativeMediaError) as info:
        decode_data_uri("data:image/png;base64,!!!notbase64")
    assert info.value.detail["code"] == "upstream_media_fetch_failed"
    with pytest.raises(CreativeMediaError) as info:
        decode_data_uri("data:image/png;base64,AAAA", max_bytes=2)
    assert info.value.detail["code"] == "upstream_media_too_large"

    b64 = base64.b64encode(PNG).decode()
    assert decode_base64_image(b64) == (PNG, "")
    assert decode_base64_image(b64.rstrip("=")) == (PNG, "")
    with pytest.raises(CreativeMediaError) as info:
        decode_base64_image("not-base64!!")
    assert info.value.detail["code"] == "upstream_media_fetch_failed"
    with pytest.raises(CreativeMediaError) as info:
        decode_base64_image(b64, declared_mime="image/svg+xml")
    assert info.value.detail["code"] == "upstream_media_unsupported_type"


# ---------------------------------------------------------------------------
# normalize_generated_media
# ---------------------------------------------------------------------------


def test_normalize_generated_media_localizes_url_and_audits_without_leaking(
    tmp_path, monkeypatch
) -> None:
    store = _install_fake_store(tmp_path, monkeypatch)
    captured: list[str] = []

    def fake_open(request, *, timeout):
        captured.append(request.full_url)
        return _FakeResponse(PNG, content_type="image/png", content_length=len(PNG))

    monkeypatch.setattr(media_localizer, "_open_url", fake_open)
    result = {
        "created": 123,
        "data": [{"url": PUBLIC_URL, "revised_prompt": "a cat", "model": "seedream-5.5"}],
    }
    normalized = normalize_generated_media(
        result, protocol="openai", base_url="https://free.example.test", call_id="call-1"
    )
    assert normalized is result
    item = result["data"][0]
    assert item["url"] == "https://free.example.test/images/2026/12/27/01.png"
    assert item["revised_prompt"] == "a cat"
    assert (item["width"], item["height"]) == (3, 2)
    assert item["content_type"] == "image/png"
    assert captured == [PUBLIC_URL]
    assert store.saved[0]["data"] == PNG

    audit = result["_creative_media_audit"][0]
    assert audit["call_id"] == "call-1"
    assert audit["protocol"] == "openai"
    assert audit["source_protocol"] == "openai"
    assert audit["source_kind"] == "url"
    assert audit["upstream_host"] == "93.184.216.34"
    assert audit["upstream_url_sha256"] == hashlib.sha256(PUBLIC_URL.encode()).hexdigest()
    assert audit["upstream_url"] == "https://93.184.216.34/seedream.png"
    assert audit["bytes"] == len(PNG)
    assert audit["sha256"] == hashlib.sha256(PNG).hexdigest()
    assert audit["local_rel"] == store.saved[0]["rel"]
    # The signed upstream URL must not be present anywhere in the result or
    # in the audit file - only host / origin / hash.
    assert PUBLIC_URL not in json.dumps(result, ensure_ascii=False)
    audit_text = store.audit_file.read_text(encoding="utf-8")
    assert "TOP-SECRET-SIG" not in audit_text
    assert PUBLIC_URL not in audit_text
    record = json.loads(audit_text.splitlines()[0])
    assert record["upstream_host"] == "93.184.216.34"
    assert record["upstream_url_sha256"] == audit["upstream_url_sha256"]


def test_normalize_generated_media_data_uri_and_b64_are_saved_locally(
    tmp_path, monkeypatch
) -> None:
    store = _install_fake_store(tmp_path, monkeypatch)
    monkeypatch.setattr(
        media_localizer,
        "_open_url",
        lambda request, *, timeout: (_ for _ in ()).throw(AssertionError("no HTTP expected")),
    )
    b64 = base64.b64encode(PNG).decode()
    data_uri = "data:image/png;base64," + b64
    result = {
        "data": [
            {"url": data_uri, "b64_json": b64, "revised_prompt": "one"},
            {"b64_json": b64, "revised_prompt": "two"},
        ]
    }
    normalized = normalize_generated_media(
        result, protocol="openai", base_url="https://free.example.test", call_id="c2"
    )
    first, second = normalized["data"]
    assert first["url"].startswith("https://free.example.test/images/")
    assert second["url"].startswith("https://free.example.test/images/")
    assert first["b64_json"] == b64 and second["b64_json"] == b64
    assert not first["url"].startswith("data:")
    assert [saved["data"] for saved in store.saved] == [PNG, PNG]
    # The first item offers both a data URI and b64_json; inline base64 wins
    # (no HTTP, same bytes either way).
    assert [audit["source_kind"] for audit in normalized["_creative_media_audit"]] == [
        "base64",
        "base64",
    ]
    # No upstream URL exists for inline data.
    assert all(audit["upstream_host"] == "" for audit in normalized["_creative_media_audit"])


def test_normalize_generated_media_is_all_or_nothing_for_multiple_images(
    tmp_path, monkeypatch
) -> None:
    store = _install_fake_store(tmp_path, monkeypatch)
    good_uri = "data:image/png;base64," + base64.b64encode(PNG).decode()
    bad_uri = "data:image/png;base64," + base64.b64encode(b"not an image").decode()

    with pytest.raises(CreativeMediaError) as info:
        normalize_generated_media(
            {"data": [{"url": good_uri}, {"url": bad_uri}]},
            protocol="openai",
            base_url="https://free.example.test",
        )
    assert info.value.detail["code"] == "upstream_media_unsupported_type"
    assert store.saved == []
    assert not store.root.exists() or not any(store.root.rglob("*"))

    normalized = normalize_generated_media(
        {"data": [{"url": good_uri}, {"url": good_uri}]},
        protocol="openai",
        base_url="https://free.example.test",
    )
    assert [item["url"] for item in normalized["data"]] == [
        "https://free.example.test/images/2026/12/27/01.png",
        "https://free.example.test/images/2026/12/27/02.png",
    ]
    assert len(store.saved) == 2
    assert len(normalized["_creative_media_audit"]) == 2


def test_normalize_generated_media_url_failure_leaves_no_saved_asset(
    tmp_path, monkeypatch
) -> None:
    store = _install_fake_store(tmp_path, monkeypatch)
    calls = 0

    def fake_open(request, *, timeout):
        nonlocal calls
        calls += 1
        if calls == 1:
            return _FakeResponse(PNG, content_length=len(PNG))
        raise urllib.error.URLError("unreachable")

    monkeypatch.setattr(media_localizer, "_open_url", fake_open)
    with pytest.raises(CreativeMediaError) as info:
        normalize_generated_media(
            {"data": [{"url": PUBLIC_URL}, {"url": PUBLIC_URL_2}]},
            protocol="openai",
            base_url="https://free.example.test",
        )
    assert info.value.detail["code"] == "upstream_media_fetch_failed"
    assert store.saved == []
    assert calls == 2


def test_normalize_generated_media_only_handles_openai_protocol(tmp_path, monkeypatch) -> None:
    store = _install_fake_store(tmp_path, monkeypatch)
    result = {"data": [{"url": "https://cdn.example.test/official.png"}]}
    unchanged = normalize_generated_media(result, protocol="official")
    assert unchanged is result
    assert result["data"][0]["url"] == "https://cdn.example.test/official.png"
    assert "_creative_media_audit" not in result
    assert store.saved == []


def test_normalize_generated_media_is_idempotent_and_zero_timeout_raises(
    tmp_path, monkeypatch
) -> None:
    store = _install_fake_store(tmp_path, monkeypatch)
    monkeypatch.setattr(
        media_localizer,
        "_open_url",
        lambda request, *, timeout: _FakeResponse(PNG, content_length=len(PNG)),
    )
    result = {"data": [{"url": PUBLIC_URL}]}
    first = normalize_generated_media(result, protocol="openai", base_url="https://free.example.test")
    again = normalize_generated_media(result, protocol="openai", base_url="https://free.example.test")
    assert again is first
    assert len(store.saved) == 1

    with pytest.raises(CreativeMediaError) as info:
        normalize_generated_media(
            {"data": [{"url": PUBLIC_URL}]},
            protocol="openai",
            base_url="https://free.example.test",
            timeout=0,
        )
    assert info.value.detail["code"] == "upstream_media_timeout"


def test_localize_image_source_returns_documented_metadata(tmp_path, monkeypatch) -> None:
    store = _install_fake_store(tmp_path, monkeypatch)
    monkeypatch.setattr(
        media_localizer,
        "_open_url",
        lambda request, *, timeout: _FakeResponse(PNG, content_length=len(PNG)),
    )
    record = media_localizer.localize_image_source(
        PUBLIC_URL, base_url="https://free.example.test", call_id="c3"
    )
    assert record["url"] == "https://free.example.test/images/2026/12/27/01.png"
    assert record["bytes"] == len(PNG)
    assert record["sha256"] == hashlib.sha256(PNG).hexdigest()
    assert (record["width"], record["height"]) == (3, 2)
    assert record["content_type"] == "image/png"
    assert record["upstream_host"] == "93.184.216.34"
    assert record["upstream_url"] == "https://93.184.216.34/seedream.png"
    assert "TOP-SECRET-SIG" not in json.dumps(record)
    assert store.saved and store.saved[0]["data"] == PNG

    inline = media_localizer.localize_image_source(
        "data:image/png;base64," + base64.b64encode(PNG).decode(),
        base_url="https://free.example.test",
    )
    assert "/images/" in inline["url"]
    assert inline["source_kind"] == "data_uri"
    assert inline["upstream_host"] == ""


def test_normalize_generated_media_timeout_budget_is_shared_and_value_error_free(
    tmp_path, monkeypatch
) -> None:
    store = _install_fake_store(tmp_path, monkeypatch)
    timeouts: list[float] = []

    def fake_fetch(url, *, timeout=60.0, max_bytes=None):
        timeouts.append(timeout)
        assert url == PUBLIC_URL
        assert max_bytes == media_localizer.MAX_MEDIA_BYTES
        return PNG, "image/png"

    monkeypatch.setattr(media_localizer, "fetch_remote_image", fake_fetch)
    normalize_generated_media(
        {"data": [{"url": PUBLIC_URL}, {"url": PUBLIC_URL}]},
        protocol="openai",
        base_url="https://free.example.test",
        timeout=10,
    )
    assert len(timeouts) == 2
    assert 0 < timeouts[0] <= 10
    assert 0 < timeouts[1] <= 10
    assert len(store.saved) == 2
