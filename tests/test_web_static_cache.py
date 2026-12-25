from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from api.web_cache import static_cache_headers


def test_hashed_asset_is_immutable():
    headers = static_cache_headers(Path("/app/web_dist/assets/index-abc123.js"))
    assert headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_vendor_asset_has_bounded_cache_and_revalidation():
    headers = static_cache_headers(Path("/app/web_dist/vendor/echarts/echarts.min.js"))
    assert "max-age=86400" in headers["Cache-Control"]
    assert "stale-while-revalidate=604800" in headers["Cache-Control"]
    assert "immutable" not in headers["Cache-Control"]


def test_root_static_file_has_short_cache():
    headers = static_cache_headers(Path("/app/web_dist/logo.svg"))
    assert headers["Cache-Control"] == "public, max-age=3600"


def test_served_hashed_asset_gets_immutable_cache_header(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    assets.mkdir()
    asset = assets / "index-test123.js"
    asset.write_text("console.log('test')", encoding="utf-8")
    monkeypatch.setattr("api.app.resolve_web_asset", lambda _path: asset)

    client = TestClient(create_app())
    response = client.get("/assets/index-test123.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
