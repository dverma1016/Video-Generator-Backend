import base64
import time
from pathlib import Path

import httpx


class OpenAIImageAgent:
    """Scene art through the OpenAI Images API (gpt-image-* models). References keep characters consistent."""

    def __init__(self, api_key: str, model: str, quality: str = "medium") -> None:
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is empty. Put your key in .env")
        self.api_key = api_key
        self.model = model
        self.quality = quality

    def generate(self, prompt: str, destination: Path, *, references: list[Path] | None = None, timeout: int = 400) -> None:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        refs = [path for path in (references or []) if path.is_file()][:4]
        last_detail = ""
        for attempt in range(4):
            try:
                if refs:
                    response = httpx.post(
                        "https://api.openai.com/v1/images/edits", headers=headers, timeout=timeout,
                        data={"model": self.model, "prompt": prompt, "size": "1024x1024", "quality": self.quality},
                        files=[("image[]", (path.name, path.read_bytes(), "image/png")) for path in refs],
                    )
                else:
                    response = httpx.post(
                        "https://api.openai.com/v1/images/generations", headers=headers, timeout=timeout,
                        json={"model": self.model, "prompt": prompt, "size": "1024x1024", "quality": self.quality, "n": 1},
                    )
            except httpx.HTTPError as exc:
                last_detail = str(exc)
                time.sleep(5 * (attempt + 1))
                continue
            if response.status_code in (429, 500, 502, 503) and "insufficient_quota" not in response.text:
                last_detail = f"{response.status_code}: {response.text[:300]}"
                time.sleep(10 * (attempt + 1))
                continue
            if response.status_code >= 400:
                raise RuntimeError(f"OpenAI image request failed ({response.status_code}): {response.text[:600]}")
            item = (response.json().get("data") or [{}])[0]
            if item.get("b64_json"):
                image = base64.b64decode(item["b64_json"])
            elif item.get("url"):
                image = httpx.get(item["url"], timeout=120).content
            else:
                raise RuntimeError(f"OpenAI returned no image: {response.text[:300]}")
            if len(image) < 1024:
                raise RuntimeError("OpenAI returned an invalid image")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(image)
            return
        raise RuntimeError(f"OpenAI image generation failed after retries: {last_detail}")
