import platform
import shutil
import subprocess
from pathlib import Path

import httpx

from ..config import AppConfig
from .preflight import key_status


def _command(executable: str, args: list[str]) -> dict:
    resolved = shutil.which(executable) or (executable if Path(executable).is_file() else None)
    if not resolved:
        return {"available": False, "path": None, "detail": f"{executable} was not found"}
    try:
        result = subprocess.run([resolved, *args], capture_output=True, text=True, timeout=8, check=False)
        output = (result.stdout or result.stderr).splitlines()
        return {"available": result.returncode == 0, "path": resolved, "detail": output[0] if output else "Detected"}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "path": resolved, "detail": str(exc)}


def _key(provider: str, value: str) -> dict:
    state, detail = key_status(provider, value)
    return {"available": state in ("ok", "unreachable"), "detail": detail}


def _reachable(url: str) -> dict:
    try:
        httpx.get(url, timeout=5)
        return {"available": True, "endpoint": url}
    except httpx.HTTPError as exc:
        return {"available": False, "endpoint": url, "detail": f"cannot reach {url}: {exc}"}


def run_diagnostics(config: AppConfig) -> dict:
    output_root = Path(config.output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(output_root)
    try:
        import edge_tts  # noqa: F401
        edge = {"available": True, "detail": "edge-tts installed"}
    except ImportError:
        edge = {"available": False, "detail": "pip install edge-tts"}
    return {
        "platform": {"system": platform.system(), "release": platform.release(), "python": platform.python_version(), "disk_free_gb": round(disk.free / (1024**3), 1)},
        "tools": {
            "ffmpeg": _command(config.ffmpeg_executable, ["-version"]),
            "ffprobe": _command(config.ffprobe_executable, ["-version"]),
            "edge_tts": edge,
        },
        "services": {
            "gemini_api_key": _key("gemini", config.gemini_api_key),
            "gemini_api": _reachable("https://generativelanguage.googleapis.com"),
            **({"openai_api_key": _key("openai", config.openai_api_key)} if config.image_mode == "api" else {}),
        },
        "files": {
            "fonts_dir": {"available": Path(config.fonts_dir).is_dir(), "path": str(config.fonts_dir)},
            "output_root": {"available": output_root.is_dir(), "path": str(output_root)},
        },
    }
