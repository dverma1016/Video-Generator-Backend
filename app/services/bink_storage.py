"""Supabase Storage is the source of truth for the BINK assets (poses, overlays, sheets, reference, studio).

The rest of the app reads BINK from local paths (FFmpeg and the image models need real files), so this module keeps
`<ASSETS_ROOT>/{characters,backgrounds}/bink` in step with the private bucket: a file that is missing locally, or whose
size differs from the bucket, is downloaded again. Without Supabase settings it does nothing (local files are used).
"""

from __future__ import annotations

import logging

import httpx


log = logging.getLogger(__name__)
PREFIXES = ("characters/bink", "backgrounds/bink")


def _list(client: httpx.Client, base: str, bucket: str, headers: dict, prefix: str) -> list[tuple[str, int]]:
    files: list[tuple[str, int]] = []
    offset = 0
    while True:
        r = client.post(f"{base}/object/list/{bucket}", headers=headers,
                        json={"prefix": prefix, "limit": 100, "offset": offset})
        r.raise_for_status()
        items = r.json()
        for item in items:
            path = f"{prefix}/{item['name']}"
            if item.get("id") is None:  # a folder
                files.extend(_list(client, base, bucket, headers, path))
            else:
                files.append((path, int((item.get("metadata") or {}).get("size") or -1)))
        if len(items) < 100:
            return files
        offset += 100


def sync_bink_assets(config) -> dict:
    """Download missing/changed BINK files from Supabase. Never raises: returns a small status dict."""
    if not (config.supabase_url and config.supabase_service_role_key):
        return {"enabled": False}
    key = config.supabase_service_role_key
    base = f"{config.supabase_url.rstrip('/')}/storage/v1"
    headers = {"Authorization": f"Bearer {key}", "apikey": key}
    bucket = config.supabase_bink_bucket
    assets_root = config.assets_root
    downloaded = 0
    try:
        with httpx.Client(timeout=120) as client:
            remote = [f for prefix in PREFIXES for f in _list(client, base, bucket, headers, prefix)]
            for path, size in remote:
                target = assets_root / path
                if target.is_file() and (size < 0 or target.stat().st_size == size):
                    continue
                r = client.get(f"{base}/object/{bucket}/{path}", headers=headers)
                r.raise_for_status()
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(r.content)
                downloaded += 1
    except (httpx.HTTPError, OSError, KeyError, ValueError) as error:
        log.warning("BINK sync from Supabase failed, using local files: %s", error)
        return {"enabled": True, "ok": False, "error": str(error)}
    return {"enabled": True, "ok": True, "files": len(remote), "downloaded": downloaded}
