"""The Short videos' picture maker: Cloudflare FLUX.2 klein in a vertical 9:16 frame, with the characters' reference sheets attached so they keep their faces.

It has the same `generate(prompt, destination, references=...)` as the older OpenAI painter, so the pipeline treats them alike."""
import subprocess
from collections.abc import Sequence
from pathlib import Path

from ..config import get_config
from .cloudflare_images import CloudflareImages, ImageFlagged


class CloudflarePainter:
    def __init__(self, ffmpeg: str) -> None:
        config = get_config()
        self.client = CloudflareImages(config.cloudflare_account_id, config.cloudflare_api_token, config.cloudflare_image_model, config.short_image_width, config.short_image_height)
        self.ffmpeg = ffmpeg

    def generate(self, prompt: str, destination: Path, references: Sequence[Path] | None = None) -> None:
        """Make one picture and save it as a PNG at `destination` (the editor and the upload page expect .png names)."""
        refs = [path for path in (references or []) if path.is_file()][:3]
        raw = destination.with_suffix(".jpg")
        try:
            try:
                self.client.generate(prompt, raw, refs[0] if refs else None, refs[1:])
            except ImageFlagged:  # the filter disliked the picture together with the references: ask once without them
                if not refs:
                    raise
                self.client.generate(prompt, raw, None)
            destination.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run([self.ffmpeg, "-y", "-loglevel", "error", "-i", str(raw), str(destination)], capture_output=True, text=True, timeout=120, check=False)
            if result.returncode != 0:
                raise RuntimeError(f"Could not save the picture: {result.stderr[-200:]}")
        finally:
            raw.unlink(missing_ok=True)
