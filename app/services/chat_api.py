"""One JSON answer from any OpenAI-compatible chat API (OpenAI, Groq): the same request shape, only the address and key differ."""
import json
import re
import time

import httpx

OPENAI_URL = "https://api.openai.com/v1/chat/completions"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
RETRY_IN = re.compile(r"try again in\s*(?:(\d+)m)?\s*([\d.]+)s", re.I)
TOKEN_NUMBERS = re.compile(r"Limit (\d+), Used (\d+), Requested (\d+)")
MAX_WAIT = 95.0  # a per-minute limit opens again within a minute; longer waits are left to the caller (pause and resume later)


def retry_wait(text: str, headers: httpx.Headers | dict, attempt: int) -> float:
    """How long to wait before asking again: what the service says ('try again in 15.6s'), else a growing pause."""
    found = RETRY_IN.search(text)
    if found:
        return min(MAX_WAIT, int(found.group(1) or 0) * 60 + float(found.group(2)) + 1.5)
    header = headers.get("retry-after", "")
    if header.replace(".", "", 1).isdigit():
        return min(MAX_WAIT, float(header) + 1.0)
    return 6.0 * (attempt + 1)


def too_large(text: str) -> bool:
    """A single request bigger than the per-minute limit can never pass, however long it waits."""
    numbers = TOKEN_NUMBERS.search(text)
    return bool(numbers) and int(numbers.group(3)) > int(numbers.group(1))


def salvage_json(text: str) -> str:
    """The JSON a service refused ('Failed to validate JSON ... failed_generation') when it is in fact usable: returned when it parses, else ''."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return ""
    candidate = text[start:end + 1]
    try:
        raw = json.loads(candidate)
    except ValueError:
        try:  # the failed text sits inside the error as an escaped string
            raw = json.loads(json.loads('"' + candidate.replace('"', '\\"') + '"'))
        except ValueError:
            return ""
    return json.dumps(raw, ensure_ascii=False) if isinstance(raw, dict) else ""


def bad_json_error(text: str) -> bool:
    return "validate json" in text.lower() or "generate json" in text.lower() or "json_validate_failed" in text.lower()


def chat_json(url: str, key: str, model: str, system: str, user: str, label: str = "OpenAI", extra: dict | None = None) -> str:
    """One chat completion in JSON mode; the system prompt must say what JSON to return.

    `extra` adds request fields (for example a smaller output cap); a service that rejects them is asked again without. A rate limit is waited out for as long
    as the service says it lasts (up to MAX_WAIT) instead of giving up after a few seconds."""
    last = ""
    for attempt in range(5):
        body = {"model": model, "response_format": {"type": "json_object"}, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], **(extra or {})}
        try:
            response = httpx.post(url, headers={"Authorization": f"Bearer {key}"}, timeout=180, json=body)
        except httpx.HTTPError as exc:
            last = str(exc)
            time.sleep(4 * (attempt + 1))
            continue
        text = response.text
        if response.status_code == 400 and extra and ("reasoning" in text.lower() or "max_completion_tokens" in text.lower() or "max_tokens" in text.lower()):
            extra = None  # this model does not take those fields
            continue
        if response.status_code == 400 and bad_json_error(text):  # the model wrote broken JSON this time (it differs every time): use what can be saved, else ask again
            try:
                failed = response.json().get("error", {}).get("failed_generation", "")
            except ValueError:
                failed = ""
            saved = salvage_json(failed) if failed else ""
            if saved:
                return saved
            last = f"400: {text[:200]}"
            time.sleep(1.5)
            continue
        if response.status_code == 429 and ("per day" in text.lower() or "(tpd)" in text.lower()):
            raise RuntimeError(f"{label} daily limit reached: {text[:200]}")
        if response.status_code == 429 and too_large(text):
            raise RuntimeError(f"{label} request is larger than its per-minute limit: {text[:200]}")
        if response.status_code in (429, 500, 502, 503) and "insufficient_quota" not in text:
            last = f"{response.status_code}: {text[:200]}"
            time.sleep(retry_wait(text, response.headers, attempt))
            continue
        if response.status_code >= 400:
            raise RuntimeError(f"{label} request failed ({response.status_code}): {text[:300]}")
        content = (response.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
        if content:
            return content
        last = "empty response"
    raise RuntimeError(f"{label} request failed after retries: {last}")
