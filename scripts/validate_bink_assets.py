"""Deployment preflight for the canonical Bink host package."""

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_config  # noqa: E402
from app.services.bink_assets import BinkAssetLibrary  # noqa: E402


def main() -> int:
    character_root = get_config().assets_root / "characters" / "bink"
    library = BinkAssetLibrary(character_root, character_root / "manifest.json")
    missing = library.missing_files()
    if missing:
        print("Bink asset package is incomplete:")
        for path in missing:
            print(f"- {path}")
        return 1
    if library.data.get("identity_version") != "2026-v2":
        print("Unexpected Bink identity version:", library.data.get("identity_version"))
        return 1
    print(f"Bink assets OK: {len(library.data.get('poses', []))} registered poses, identity {library.data['identity_version']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
