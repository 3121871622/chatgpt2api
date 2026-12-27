"""1.9.62: downloadable PHP image-bed source package from the settings panel.

The console exposes ``GET /api/image-storage/imagebed/source`` so users can
obtain the self-hosted PHP image bed without cloning the repository.  The
archive must contain the generic distribution (README / API / lib / config
template / nginx sample / helpers), never a live ``config.php`` or internal
deployment hosts, and it must rebuild when the packaged files change.
"""

from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import create_app

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
BASE = "/api/image-storage/imagebed"
PACKAGE_FILES = (
    "README.md",
    "api.php",
    "lib.php",
    "config.example.php",
    "nginx.conf.sample",
    ".htaccess",
    "upload.html",
    "upload_image.py",
)
REPO_PACKAGE = Path(__file__).resolve().parents[1] / "imagebed"


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def _archive(response) -> zipfile.ZipFile:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/zip")
    disposition = response.headers.get("content-disposition", "")
    assert "attachment" in disposition
    assert "qingmeng-imagebed-php-source.zip" in disposition
    return zipfile.ZipFile(io.BytesIO(response.content))


def test_source_download_requires_admin(client: TestClient) -> None:
    assert client.get(f"{BASE}/source").status_code == 401


def test_source_zip_contains_generic_package(client: TestClient) -> None:
    response = client.get(f"{BASE}/source", headers=HEADERS)
    archive = _archive(response)
    names = sorted(archive.namelist())
    assert names == sorted(f"qingmeng-imagebed/{name}" for name in PACKAGE_FILES)
    assert "qingmeng-imagebed/config.php" not in names

    readme = archive.read("qingmeng-imagebed/README.md").decode("utf-8")
    assert "倾梦图床 PHP 版" in readme
    assert "下载源码" not in readme  # distribution doc, not the console copy
    assert "img.example.com" in readme
    config = archive.read("qingmeng-imagebed/config.example.php").decode("utf-8")
    assert "CHANGE_ME_TO_A_LONG_RANDOM_TOKEN" in config
    assert "img.example.com" in config

    # No internal deployment hosts or tokens may leak into the distributable.
    # The former admin token literal is intentionally not repeated in source;
    # the remaining internal hosts/domains still guard against package leaks.
    for forbidden in ("317ak", "43.139.53.57", "171.80.2.230", "111.170.18.164"):
        for name in names:
            text = archive.read(name).decode("utf-8", errors="ignore")
            assert forbidden not in text, (forbidden, name)


def test_source_missing_directory_returns_404(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("QINGMENG_IMAGEBED_SOURCE_DIR", str(tmp_path / "missing"))
    response = client.get(f"{BASE}/source", headers=HEADERS)
    assert response.status_code == 404
    assert "imagebed source package" in response.json()["detail"]["error"]


def test_source_skips_live_config_and_rebuilds_on_change(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = tmp_path / "imagebed"
    shutil.copytree(REPO_PACKAGE, root)
    # Even if an operator drops a real config.php next to the templates, it must
    # never be packaged: only the explicit file list is included.
    (root / "config.php").write_text(
        "<?php define('IMAGE_BED_TOKEN', 'super-secret-live-token');\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("QINGMENG_IMAGEBED_SOURCE_DIR", str(root))

    first = client.get(f"{BASE}/source", headers=HEADERS)
    first_archive = _archive(first)
    names = first_archive.namelist()
    assert "qingmeng-imagebed/config.php" not in names
    assert b"super-secret-live-token" not in first.content

    readme = root / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8") + "\n<!-- rebuilt-marker -->\n",
        encoding="utf-8",
    )
    second = client.get(f"{BASE}/source", headers=HEADERS)
    second_archive = _archive(second)
    assert "rebuilt-marker" in second_archive.read("qingmeng-imagebed/README.md").decode("utf-8")
    assert first.content != second.content
