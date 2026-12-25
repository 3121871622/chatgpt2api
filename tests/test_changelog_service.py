from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import system as system_api
from services import changelog_service as changelog_module
from services.changelog_service import ChangelogService

SAMPLE = """# 更新日志

> 版本规则：小功能/优化/修复 → 小版本号；大更新 → 大版本号。

## [1.0.4] 2026-10-24

### 新增

+ [新增] 控制台内置更新日志查看器
  支持折叠与版本高亮
+ [新增] 本地接口 `/api/system/changelog`

### 修复

+ [修复] 账号页 500 条分页偶发卡顿

## [1.0.3] 2026-10-24

### 修复

+ [修复] 批量操作进度轮询 16MB

---

## 历史版本（重构前）

## 3.2.4 - 2026-10-21

+ [新增] 旧版最后一条记录
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "CHANGELOG.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_parses_releases_sections_and_items(tmp_path: Path) -> None:
    service = ChangelogService(_write(tmp_path, SAMPLE))
    view = service.view(limit=10)

    assert view["available"] is True
    assert [release["version"] for release in view["releases"]] == ["1.0.4", "1.0.3"]
    first = view["releases"][0]
    assert first["date"] == "2026-10-24"
    assert [section["title"] for section in first["sections"]] == ["新增", "修复"]
    assert first["sections"][0]["items"][0]["type"] == "新增"
    # Continuation lines are merged into the previous item.
    assert "支持折叠与版本高亮" in first["sections"][0]["items"][0]["text"]
    assert view["releases"][1]["sections"][0]["items"][0]["type"] == "修复"


def test_archive_releases_are_separated(tmp_path: Path) -> None:
    service = ChangelogService(_write(tmp_path, SAMPLE))
    view = service.view(limit=10)
    assert [release["version"] for release in view["archive"]] == ["3.2.4"]
    assert view["totals"] == {"releases": 2, "archive": 1}


def test_release_heading_with_title_suffix_is_parsed(tmp_path: Path) -> None:
    text = (
        "# 更新日志\n\n"
        "## [2.5.5] 2026-12-26 05:19 — 无限画布平移 / Ctrl 滚轮缩放\n\n"
        "### Added — 画布基础操作\n"
        "- 支持平移\n"
    )
    service = ChangelogService(_write(tmp_path, text))
    view = service.view(limit=10)
    assert [release["version"] for release in view["releases"]] == ["2.5.5"]
    assert view["releases"][0]["date"] == "2026-12-26"
    assert view["releases"][0]["time"] == "05:19"
    assert "支持平移" in view["releases"][0]["sections"][0]["items"][0]["text"]


def test_limit_is_applied(tmp_path: Path) -> None:
    service = ChangelogService(_write(tmp_path, SAMPLE))
    assert len(service.view(limit=1)["releases"]) == 1


def test_missing_file_returns_empty_view(tmp_path: Path) -> None:
    service = ChangelogService(tmp_path / "does-not-exist.md")
    view = service.view()
    assert view["available"] is False
    assert view["releases"] == [] and view["archive"] == []


def test_cache_invalidates_on_file_change(tmp_path: Path) -> None:
    path = _write(tmp_path, SAMPLE)
    service = ChangelogService(path)
    assert len(service.view()["releases"]) == 2
    path.write_text(
        SAMPLE.replace("## [1.0.3] 2026-10-24", "## [1.0.5] 2026-10-25"),
        encoding="utf-8",
    )
    versions = [release["version"] for release in service.view()["releases"]]
    assert versions == ["1.0.4", "1.0.5"]


def test_view_payload_matches_view_and_etag_tracks_content(tmp_path: Path) -> None:
    service = ChangelogService(_write(tmp_path, SAMPLE))
    body, etag = service.view_payload(limit=2)

    assert json.loads(body) == service.view(limit=2)
    assert etag == '"' + hashlib.sha1(body).hexdigest() + '"'
    # The cached bytes are reused while the content hash is unchanged.
    again, again_etag = service.view_payload(limit=2)
    assert again is body and again_etag == etag

    _write(tmp_path, SAMPLE.replace("## [1.0.3] 2026-10-24", "## [1.0.5] 2026-10-25"))
    updated, updated_etag = service.view_payload(limit=2)
    assert updated_etag != etag
    assert [release["version"] for release in json.loads(updated)["releases"]] == ["1.0.4", "1.0.5"]


def test_view_payload_etag_changes_with_version_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    version_file = tmp_path / "VERSION"
    version_file.write_text("1.9.0\n", encoding="utf-8")
    monkeypatch.setattr(changelog_module, "VERSION_FILE", version_file)
    service = ChangelogService(_write(tmp_path, SAMPLE))

    body, etag = service.view_payload(limit=10)
    assert json.loads(body)["current_version"] == "1.9.0"

    version_file.write_text("1.9.1\n", encoding="utf-8")
    updated, updated_etag = service.view_payload(limit=10)
    assert updated_etag != etag
    assert json.loads(updated)["current_version"] == "1.9.1"


def test_view_payload_etag_tracks_limit(tmp_path: Path) -> None:
    service = ChangelogService(_write(tmp_path, SAMPLE))
    _, etag_one = service.view_payload(limit=1)
    _, etag_two = service.view_payload(limit=2)
    assert etag_one != etag_two


@pytest.fixture()
def changelog_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    path = _write(tmp_path, SAMPLE)
    monkeypatch.setattr(system_api, "changelog_service", ChangelogService(path))
    app = FastAPI()
    app.include_router(system_api.create_router("test-version"))
    app.state.changelog_path = path
    return TestClient(app)


HEADERS = {"Authorization": "Bearer test-auth-key"}


def test_changelog_endpoint_returns_etag_and_304(changelog_client: TestClient) -> None:
    response = changelog_client.get("/api/system/changelog?limit=2", headers=HEADERS)
    assert response.status_code == 200
    etag = response.headers["etag"]
    assert etag.startswith('"') and etag.endswith('"')
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.headers["content-type"].startswith("application/json")
    assert json.loads(response.content)["totals"] == {"releases": 2, "archive": 1}

    conditional = changelog_client.get(
        "/api/system/changelog?limit=2",
        headers={**HEADERS, "If-None-Match": etag},
    )
    assert conditional.status_code == 304
    assert conditional.content == b""
    assert conditional.headers["etag"] == etag

    # Weak and list forms of If-None-Match are accepted.
    weak = changelog_client.get(
        "/api/system/changelog?limit=2",
        headers={**HEADERS, "If-None-Match": f"W/{etag}"},
    )
    assert weak.status_code == 304
    listed = changelog_client.get(
        "/api/system/changelog?limit=2",
        headers={**HEADERS, "If-None-Match": f'"other", {etag}'},
    )
    assert listed.status_code == 304
    wildcard = changelog_client.get(
        "/api/system/changelog?limit=2",
        headers={**HEADERS, "If-None-Match": "*"},
    )
    assert wildcard.status_code == 304

    # A different limit yields a different entity tag (and therefore a 200).
    other_limit = changelog_client.get(
        "/api/system/changelog?limit=1",
        headers={**HEADERS, "If-None-Match": etag},
    )
    assert other_limit.status_code == 200
    assert other_limit.headers["etag"] != etag

    # Stale validators get the fresh body after CHANGELOG.md changes.
    path: Path = changelog_client.app.state.changelog_path
    path.write_text(
        SAMPLE.replace("## [1.0.3] 2026-10-24", "## [1.0.5] 2026-10-25"),
        encoding="utf-8",
    )
    refreshed = changelog_client.get(
        "/api/system/changelog?limit=2",
        headers={**HEADERS, "If-None-Match": etag},
    )
    assert refreshed.status_code == 200
    assert refreshed.headers["etag"] != etag
    assert [r["version"] for r in json.loads(refreshed.content)["releases"]] == ["1.0.4", "1.0.5"]


def test_changelog_endpoint_401_without_auth(changelog_client: TestClient) -> None:
    assert changelog_client.get("/api/system/changelog").status_code == 401
