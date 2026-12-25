"""本地更新日志（CHANGELOG.md）解析与投影。

控制台需要一个「更新日志」入口，但项目已经移除了任何联网版本检查，所以这里只读取
仓库自带的 CHANGELOG.md，按版本拆成结构化数据供前端展示：

    ## [1.0.4] 2026-10-24
    ### 新增
    + [新增] 控制台内置更新日志查看器
    （两个空格开头的续行会合并到上一条）

解析结果按文件 mtime + size 缓存，编辑日志后无需重启即可看到新内容。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CHANGELOG_PATH = _ROOT / "CHANGELOG.md"
VERSION_FILE = _ROOT / "VERSION"

_RELEASE_PATTERN = re.compile(
    r"^##\s+(?:\[(?P<bracket>[^\]]+)\]|(?P<plain>\S+))"
    r"\s*(?:[-–—]\s*)?(?P<date>\d{4}-\d{2}-\d{2})?"
    r"(?:\s+(?P<time>\d{2}:\d{2}))?"
    # Release headings may carry a short title after the date, e.g.
    # ``## [2.2.0] 2026-12-26 04:00 — 三独立创作菜单``.  It is display-only;
    # the version comes from the leading bracket/plain token.
    r"(?:\s+.*)?\s*$"
)
_SECTION_PATTERN = re.compile(r"^###\s+(?P<title>.+?)\s*$")
_ITEM_PATTERN = re.compile(r"^[+*-]\s+\[(?P<type>[^\]]+)\]\s+(?P<text>.+)$")
_ARCHIVE_MARKERS = ("历史版本", "更新日志存档")
_BODY_CACHE_LIMIT = 16


class ChangelogService:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or DEFAULT_CHANGELOG_PATH
        self._lock = Lock()
        self._cache_key: str | None = None
        self._cache: dict[str, Any] | None = None
        self._body_cache: OrderedDict[tuple[str, str, int], tuple[bytes, str]] = OrderedDict()

    # ------------------------------------------------------------------ read

    def current_version(self) -> str:
        try:
            return VERSION_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def view(self, limit: int = 10) -> dict[str, Any]:
        limit = self._clamp_limit(limit)
        releases, archive, _ = self._parse_with_key()
        return self._view(releases, archive, limit)

    def view_payload(self, limit: int = 10) -> tuple[bytes, str]:
        """Serialized JSON view plus a content-derived ETag.

        The console revalidates this endpoint while CHANGELOG.md rarely
        changes.  The cache key contains the CHANGELOG content hash, the
        VERSION text and the requested limit, so editing either file yields a
        new body/ETag immediately.  Callers can answer ``If-None-Match`` with
        304 and skip resending the (large) JSON document.
        """
        limit = self._clamp_limit(limit)
        releases, archive, content_key = self._parse_with_key()
        version = self.current_version()
        cache_key = (content_key, version, limit)
        with self._lock:
            cached = self._body_cache.get(cache_key)
            if cached is not None:
                self._body_cache.move_to_end(cache_key)
                return cached
        body = json.dumps(
            self._view(releases, archive, limit, version=version),
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        etag = f'"{hashlib.sha1(body).hexdigest()}"'
        cached = (body, etag)
        with self._lock:
            self._body_cache[cache_key] = cached
            self._body_cache.move_to_end(cache_key)
            while len(self._body_cache) > _BODY_CACHE_LIMIT:
                self._body_cache.popitem(last=False)
        return cached

    @staticmethod
    def _clamp_limit(limit: int | None) -> int:
        return max(1, min(int(limit or 10), 50))

    def _view(
        self,
        releases: list[dict[str, Any]],
        archive: list[dict[str, Any]],
        limit: int,
        *,
        version: str | None = None,
    ) -> dict[str, Any]:
        return {
            "current_version": self.current_version() if version is None else version,
            "source": self._path.name,
            "available": bool(releases or archive),
            "releases": releases[:limit],
            "archive": archive[:limit],
            "totals": {"releases": len(releases), "archive": len(archive)},
        }

    # ----------------------------------------------------------------- parse

    def _parse(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        releases, archive, _ = self._parse_with_key()
        return releases, archive

    def _parse_with_key(
        self,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        try:
            raw = self._path.read_bytes()
        except OSError:
            return [], [], "missing"
        # Content hash beats mtime for an editor that rewrites in place within
        # the same timestamp granularity; the file is only a few KB.
        key = hashlib.sha1(raw).hexdigest()
        with self._lock:
            if self._cache_key == key and self._cache is not None:
                return self._cache["releases"], self._cache["archive"], key
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return [], [], key

        releases: list[dict[str, Any]] = []
        archive: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        section: dict[str, Any] | None = None
        archived = False
        last_item: dict[str, Any] | None = None

        for raw_line in text.splitlines():
            line = raw_line.rstrip()
            stripped = line.strip()
            if not stripped:
                last_item = None
                continue
            if stripped.startswith("## "):
                heading = stripped[3:].strip()
                if any(marker in heading for marker in _ARCHIVE_MARKERS):
                    archived = True
                    current = None
                    section = None
                    last_item = None
                    continue
                match = _RELEASE_PATTERN.match(stripped)
                if match:
                    version = (match.group("bracket") or match.group("plain") or "").strip()
                    version = version.strip("[]")
                    current = {
                        "version": version,
                        "date": (match.group("date") or "").strip(),
                        "time": (match.group("time") or "").strip(),
                        "sections": [],
                        "archived": archived,
                    }
                    (archive if archived else releases).append(current)
                    section = None
                    last_item = None
                continue
            if current is None:
                continue
            match = _SECTION_PATTERN.match(stripped)
            if match:
                section = {"title": match.group("title").strip(), "items": []}
                current["sections"].append(section)
                last_item = None
                continue
            if section is None:
                section = {"title": "变更", "items": []}
                current["sections"].append(section)
            match = _ITEM_PATTERN.match(stripped)
            if match:
                last_item = {
                    "type": match.group("type").strip(),
                    "text": match.group("text").strip(),
                }
                section["items"].append(last_item)
                continue
            if last_item is not None and line.startswith("  "):
                # Continuation line of the previous item.
                last_item["text"] = f"{last_item['text']} {stripped}"
                continue
            if stripped.startswith((">", "|", "#")):
                last_item = None
                continue
            # Plain paragraph inside a release: keep it as a note item.
            last_item = {"type": "说明", "text": stripped}
            section["items"].append(last_item)

        with self._lock:
            self._cache_key = key
            self._cache = {"releases": releases, "archive": archive}
        return releases, archive, key


changelog_service = ChangelogService()
