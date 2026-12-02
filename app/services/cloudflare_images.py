"""Pictures from Cloudflare Workers AI (FLUX.2 klein): native 16:9 and an optional reference image that keeps one character looking the same.

The free plan allows 10,000 neurons a day (roughly 80-90 pictures of this size); when it is used up the caller pauses until it resets (00:00 UTC)."""
import base64
import time
from collections.abc import Sequence
from pathlib import Path

import httpx

SOFTER = " Friendly, family-safe cartoon illustration."
COVERED = " Everyone wears simple, fully covering clothes."


class ImageQuotaExhausted(RuntimeError):
    """The daily free allowance is used up: nothing more can be made until it resets."""


class ImageFlagged(RuntimeError):
    """Cloudflare's safety filter blocked this picture every time (a false alarm on a harmless prompt, usually)."""


class CloudflareImages:
    def __init__(self, account_id: str, token: str, model: str, width: int = 1344, height: int = 768) -> None:
        if not account_id or not token:
            raise RuntimeError("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are empty in .env (the token needs the Workers AI permission)")
        self.url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
        self.headers = {"Authorization": f"Bearer {token}"}
        self.width, self.height = width, height

    def generate(self, prompt: str, destination: Path, reference: Path | None = None, extras: Sequence[Path] = ()) -> None:
        """Make one picture and save it at `destination`. A reference image is sent as the character to keep (extras: more references, for scenes with several characters)."""
        reference_bytes = reference.read_bytes() if reference else None
        extra_bytes = [(path.name, path.read_bytes()) for path in extras]
        last = ""
        flags = 0
        for attempt in range(7):
            files = {"prompt": (None, prompt), "width": (None, str(self.width)), "height": (None, str(self.height))}
            if reference_bytes:
                files["input_image_0"] = (reference.name, reference_bytes, "image/png")  # type: ignore[union-attr]
                for number, (name, data) in enumerate(extra_bytes, start=1):
                    files[f"input_image_{number}"] = (name, data, "image/png")
            try:
                response = httpx.post(self.url, headers=self.headers, files=files, timeout=300)
            except httpx.HTTPError as exc:
                last = str(exc)
                time.sleep(6 * (attempt + 1))
                continue
            text = response.text[:600]
            if response.status_code == 200:
                image = (response.json().get("result") or {}).get("image")
                data = base64.b64decode(image) if image else b""
                if len(data) > 5000:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(data)
                    return
                last = "the response had no picture"
                continue
            compact = text.replace(" ", "")
            if "daily free allocation" in text or '"code":4006' in compact or '"code":3036' in compact:
                raise ImageQuotaExhausted("Cloudflare's free daily limit for pictures is used up; it resets at 00:00 UTC (05:30 India time)")
            if response.status_code in (401, 403):
                raise RuntimeError("Cloudflare rejected the token (give it the Workers AI permission): " + text[:200])
            if '"code":3030' in text.replace(" ", "") or "flagged" in text.lower():  # a harmless picture flagged by mistake: say it more gently (the caller decides what to do if it still is)
                flags += 1
                if flags > 2:
                    raise ImageFlagged("Cloudflare's safety filter blocked this picture: " + text[:160])
                prompt += SOFTER if flags == 1 else COVERED
                continue
            if response.status_code in (429, 500, 502, 503, 504):
                last = f"{response.status_code}: {text[:200]}"
                time.sleep(8 * (attempt + 1))
                continue
            raise RuntimeError(f"Cloudflare picture request failed ({response.status_code}): {text[:300]}")
        raise RuntimeError(f"Cloudflare picture request failed after retries: {last}")
