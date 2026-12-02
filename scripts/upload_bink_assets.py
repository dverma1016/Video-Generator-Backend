"""One-off/idempotent upload of the BINK assets to the private Supabase Storage bucket.

Usage (from backend/):  python scripts/upload_bink_assets.py
Folders are mirrored 1:1:  <ASSETS_ROOT>/characters/bink/** -> characters/bink/**
                           <ASSETS_ROOT>/backgrounds/bink/** -> backgrounds/bink/**
"""
from __future__ import annotations

import mimetypes
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_config  # noqa: E402

FOLDERS = ("characters/bink", "backgrounds/bink")


def main() -> int:
    cfg = get_config()
    assets = cfg.assets_root
    if not cfg.supabase_url or not cfg.supabase_service_role_key:
        print("SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY missing in .env")
        return 1
    headers = {"Authorization": f"Bearer {cfg.supabase_service_role_key}", "apikey": cfg.supabase_service_role_key}
    base = f"{cfg.supabase_url.rstrip('/')}/storage/v1/object/{cfg.supabase_bink_bucket}"
    failed = 0
    with httpx.Client(timeout=120) as client:
        for folder in FOLDERS:
            for path in sorted((assets / folder).rglob("*")):
                if not path.is_file():
                    continue
                key = path.relative_to(assets).as_posix()
                ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
                r = client.post(f"{base}/{key}", content=path.read_bytes(), headers={**headers, "Content-Type": ctype, "x-upsert": "true"})
                ok = r.status_code in (200, 201)
                failed += not ok
                print(("OK  " if ok else f"FAIL {r.status_code} {r.text[:120]} ") + key)
    print(f"done, failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
