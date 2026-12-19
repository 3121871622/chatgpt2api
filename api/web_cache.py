"""Cache policy for console static assets served by FastAPI.

The console shell is deliberately ``no-cache`` because ``index.html`` names
hashed bundles that change between container releases.  The bundles themselves
are content-addressed and can be cached forever.  Un-hashed vendor files are
cached for a day and revalidated with their ETag afterwards.

The production nginx terminator may add its own caching policy; these headers
make a direct FastAPI deployment behave the same way instead of asking the
browser to revalidate every script on every navigation.
"""

from __future__ import annotations

from pathlib import Path

_IMMUTABLE = "public, max-age=31536000, immutable"
_VENDOR = "public, max-age=86400, stale-while-revalidate=604800"
_DEFAULT = "public, max-age=3600"


def static_cache_headers(asset: Path) -> dict[str, str]:
    """Return cache headers for a resolved file below ``web_dist``."""
    parts = {part.lower() for part in asset.parts[:-1]}
    if "assets" in parts:
        # Vite writes content hashes into filenames under assets/.
        return {"Cache-Control": _IMMUTABLE}
    if "vendor" in parts:
        # Vendored files (e.g. echarts.min.js) have stable paths.
        return {"Cache-Control": _VENDOR}
    return {"Cache-Control": _DEFAULT}
