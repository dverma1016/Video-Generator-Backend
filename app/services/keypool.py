"""Several accounts per service: when one key's quota runs out, the next one is used automatically.

Nothing else in the app changes: `install()` wraps `httpx.post` once, and every call to Gemini, Groq or Cloudflare Workers AI goes through it.
If the answer says "quota used up", that key is put aside (until the reset for daily limits, a minute for per-minute limits)
and the same request is sent again with the next key. With a single key nothing changes at all.

.env:
  GEMINI_API_KEY, GEMINI_API_KEY_2 .. _20      (same for GROQ_API_KEY)
  CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN, then the same names with _2 .. _20"""
import logging
import json
import math
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ..config import get_config

log = logging.getLogger("keypool")

_lock = threading.Lock()
_blocked: dict[str, float] = {}  # key -> time.time() until which it is skipped
_original_post = httpx.post
_installed = False

USAGE_FILE = Path(__file__).resolve().parents[2] / "data" / "api_quota_usage.json"
CLOUDFLARE_DAILY_NEURONS = 10_000.0

ACCOUNT_SUFFIXES = ("",) + tuple(f"_{n}" for n in range(2, 21))  # account 1 has no suffix; accounts 2-20 in .env end with _2 .. _20
DAILY_HINTS = ("perday", "per day", "daily", "tokens per day", "requests per day", "4006")
MINUTE_BLOCK = 65.0
DAILY_BLOCK = 3600.0  # for Gemini / Groq: look again after an hour (their reset time is not told in the answer)


def _split(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[,\n;]", text or "") if part.strip()]


def _service(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if host.endswith("generativelanguage.googleapis.com"):
        return "gemini"
    if host.endswith("api.groq.com"):
        return "groq"
    if host == "api.cloudflare.com" and "/ai/run/" in url:
        return "cloudflare"
    return ""


def _keys(service: str) -> list[tuple[str, str]]:
    """Every (account, key) for the service, the main one first. `account` is only used by Cloudflare."""
    config = get_config()
    pairs: list[tuple[str, str]] = []
    for suffix in ACCOUNT_SUFFIXES:  # account 1 has no suffix
        if service == "cloudflare":
            account, token = getattr(config, "cloudflare_account_id" + suffix).strip(), getattr(config, "cloudflare_api_token" + suffix).strip()
            if account and token:
                pairs.append((account, token))
        elif service in ("gemini", "groq"):
            key = getattr(config, f"{service}_api_key{suffix}").strip()
            if key:
                pairs.append(("", key))
    seen: set[str] = set()
    return [pair for pair in pairs if not (pair[1] in seen or seen.add(pair[1]))]


def _caller_key(headers: dict) -> str:
    lowered = {str(name).lower(): str(value) for name, value in headers.items()}
    if lowered.get("x-goog-api-key"):
        return lowered["x-goog-api-key"]
    auth = lowered.get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else ""


def _is_quota(service: str, response: httpx.Response) -> tuple[bool, bool]:
    """(the key's quota is used up, it is a daily limit)"""
    text = response.text[:1500].lower().replace(" ", "")
    spaced = response.text[:1500].lower()
    if service == "cloudflare":
        hit = "dailyfreeallocation" in text or '"code":4006' in text or '"code":3036' in text
        return hit, hit
    if response.status_code == 429 or "resource_exhausted" in text:
        return True, any(hint.replace(" ", "") in text for hint in DAILY_HINTS) or "per day" in spaced
    return False, False


def _next_utc_midnight() -> float:
    now = datetime.now(timezone.utc)
    return (now.replace(hour=0, minute=1, second=0, microsecond=0) + timedelta(days=1)).timestamp()


def _swap(service: str, url: str, headers: dict, account: str, key: str) -> tuple[str, dict]:
    new_headers = {name: value for name, value in headers.items() if str(name).lower() not in ("x-goog-api-key", "authorization")}
    if service == "gemini":
        new_headers["x-goog-api-key"] = key
    else:
        new_headers["Authorization"] = f"Bearer {key}"
    if service == "cloudflare":
        url = re.sub(r"/accounts/[^/]+/", f"/accounts/{account}/", url, count=1)
    return url, new_headers


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _load_usage() -> dict:
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        return data if data.get("date") == _today() else {"date": _today(), "accounts": {}}
    except (OSError, ValueError, TypeError):
        return {"date": _today(), "accounts": {}}


def _save_usage(data: dict) -> None:
    USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = USAGE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(USAGE_FILE)


def _multipart_value(files: object, name: str, fallback: int) -> int:
    if not isinstance(files, dict):
        return fallback
    value = files.get(name)
    if isinstance(value, tuple) and len(value) > 1:
        try:
            return max(1, int(value[1]))
        except (TypeError, ValueError):
            return fallback
    return fallback


def _estimated_cloudflare_neurons(url: str, files: object, body: object = None) -> float:
    """Estimate from Cloudflare's published per-tile/megapixel model prices.

    Workers AI does not return the account's live neuron balance in inference responses,
    so the dashboard labels this value as an estimate. Input references use a conservative
    one-megapixel estimate because multipart requests do not include their dimensions.
    """
    width = _multipart_value(files, "width", 1344)
    height = _multipart_value(files, "height", 768)
    references = len([name for name in files if str(name).startswith("input_image_")]) if isinstance(files, dict) else 0
    if "flux-2-klein-9b" in url:
        megapixels = max(0.01, width * height / 1_000_000)
        output = 1363.64 + max(0.0, megapixels - 1.0) * 181.82
        return output + references * 181.82
    if "flux-1-schnell" in url:  # 1024x1024 = 4 tiles of 512x512: 4.80 per tile + 9.60 per step
        steps = int(body.get("steps", 4)) if isinstance(body, dict) else 4
        return 4 * 4.8 + steps * 9.6
    if "flux-2-klein-4b" in url:
        tiles = math.ceil(width / 512) * math.ceil(height / 512)
        return tiles * 26.05 + references * 4 * 5.37
    return 0.0


def _record_cloudflare(account: str, response: httpx.Response, url: str, files: object, body: object = None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    used_up, _ = _is_quota("cloudflare", response)
    with _lock:
        data = _load_usage()
        row = data["accounts"].setdefault(account, {
            "requests": 0, "successful_images": 0, "failed_requests": 0,
            "estimated_neurons": 0.0, "last_used": None, "last_error": None,
            "exhausted": False,
        })
        row["requests"] += 1
        row["last_used"] = now
        if response.status_code == 200:
            row["successful_images"] += 1
            row["estimated_neurons"] = round(float(row.get("estimated_neurons", 0)) + _estimated_cloudflare_neurons(url, files, body), 2)
            row["last_error"] = None
        else:
            row["failed_requests"] += 1
            row["last_error"] = f"HTTP {response.status_code}"
        if used_up:
            row["exhausted"] = True
            row["estimated_neurons"] = CLOUDFLARE_DAILY_NEURONS
            row["last_error"] = "Daily free allocation used"
        _save_usage(data)


def _header_number(response: httpx.Response, name: str) -> int | None:
    try:
        value = getattr(response, "headers", {}).get(name)
        return int(float(value)) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


KNOWN_LIMITS_FILE = Path(__file__).resolve().parents[2] / "data" / "api_known_limits.json"  # daily limits the services told us (kept across days)


def _model_of(service: str, url: str, body: object) -> str:
    if service == "gemini" and "/models/" in url:
        return url.split("/models/")[1].split(":")[0]
    if service == "groq" and isinstance(body, dict):
        return str(body.get("model", "")) or "unknown"
    return "unknown"


def _tokens_of(service: str, response: httpx.Response) -> int:
    if response.status_code != 200:
        return 0
    try:
        data = response.json()
    except (ValueError, TypeError, AttributeError):
        return 0
    if not isinstance(data, dict):
        return 0
    if service == "gemini":
        return int((data.get("usageMetadata") or {}).get("totalTokenCount") or 0)
    return int((data.get("usage") or {}).get("total_tokens") or 0)


def _limit_details(service: str, response: httpx.Response) -> dict:
    """What a 'limit reached' answer says: which limit, its size and how much is used, when the key works again, and whether the model is free at all."""
    text = str(getattr(response, "text", ""))[:4000]
    found: dict = {}
    if service == "groq":
        match = re.search(r"\((TPD|RPD|TPM|RPM|ITPM|OTPM)\):\s*Limit\s*(\d+),\s*Used\s*(\d+)", text)
        if match:
            found.update(kind=match.group(1), limit=int(match.group(2)), used=int(match.group(3)))
        wait = re.search(r"try again in ([\dhms.]+)", text)
        if wait:
            found["wait_seconds"] = sum(float(n) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[u] for n, u in re.findall(r"([\d.]+)(ms|s|m|h)", wait.group(1)))
    else:
        try:
            error = response.json().get("error", {})
        except (ValueError, TypeError, AttributeError):
            error = {}
        for detail in error.get("details", []) or []:
            if str(detail.get("retryDelay", "")).endswith("s"):
                found["wait_seconds"] = float(str(detail["retryDelay"])[:-1] or 0)
            for violation in detail.get("violations", []) or []:
                quota_id = str(violation.get("quotaId", "")).lower()
                if "perday" in quota_id and "request" in quota_id:
                    value = str(violation.get("quotaValue", ""))
                    if value.isdecimal() and int(value) > 0:
                        found.update(kind="RPD", limit=int(value), used=int(value), daily_rejected=True)
        if "limit: 0" in str(error.get("message", "")):
            found["not_free"] = True
    return found


def _remember_limit(service: str, model: str, kind: str, limit: int) -> None:
    try:
        known = json.loads(KNOWN_LIMITS_FILE.read_text(encoding="utf-8")) if KNOWN_LIMITS_FILE.is_file() else {}
    except (OSError, ValueError):
        known = {}
    known.setdefault(service, {})[model] = {"kind": kind, "limit": limit}
    KNOWN_LIMITS_FILE.parent.mkdir(parents=True, exist_ok=True)
    KNOWN_LIMITS_FILE.write_text(json.dumps(known, indent=1), encoding="utf-8")


def _known_limits() -> dict:
    try:
        return json.loads(KNOWN_LIMITS_FILE.read_text(encoding="utf-8")) if KNOWN_LIMITS_FILE.is_file() else {}
    except (OSError, ValueError):
        return {}


def _record_provider(service: str, account_number: int, response: httpx.Response, url: str = "", body: object = None) -> None:
    """Keep per-identity Gemini/Groq observations (per model: calls, tokens, limits, when it works again) without ever storing a secret key."""
    if service not in ("gemini", "groq"):
        return
    used_up, daily = _is_quota(service, response)
    model = _model_of(service, url, body)
    tokens = _tokens_of(service, response)
    details = _limit_details(service, response) if response.status_code == 429 else {}
    with _lock:
        data = _load_usage()
        providers = data.setdefault("providers", {}).setdefault(service, {})
        row = providers.setdefault(str(account_number), {
            "requests": 0, "successful_requests": 0, "failed_requests": 0,
            "last_used": None, "last_error": None, "exhausted": False,
            "limit_requests": None, "remaining_requests": None, "reset_requests": None,
        })
        row["requests"] += 1
        row["last_used"] = datetime.now(timezone.utc).isoformat()
        if 200 <= response.status_code < 300:
            row["successful_requests"] += 1
            row["last_error"] = None
        else:
            row["failed_requests"] += 1
            row["last_error"] = f"HTTP {response.status_code}"
        if used_up and daily:
            row["exhausted"] = True
            row["last_error"] = "Daily request quota used"
        per_model = row.setdefault("models", {}).setdefault(model, {"calls": 0, "ok": 0, "tokens": 0, "limited_until": None, "kind": None, "limit": None, "used_reported": None, "not_free": False, "busy_at": None})
        per_model["calls"] += 1
        per_model["tokens"] += tokens
        if 200 <= response.status_code < 300:
            per_model["ok"] += 1
            per_model["limited_until"] = None
            per_model.pop("daily_rejected", None)
        elif response.status_code == 503:
            per_model["busy_at"] = datetime.now(timezone.utc).isoformat()
        if details:
            if details.get("wait_seconds"):
                per_model["limited_until"] = (datetime.now(timezone.utc) + timedelta(seconds=details["wait_seconds"])).isoformat()
            per_model["not_free"] = bool(details.get("not_free")) or per_model.get("not_free", False)
            if details.get("kind"):
                per_model["kind"] = details["kind"]
            if details.get("limit") is not None:
                per_model["limit"], per_model["used_reported"] = details["limit"], details.get("used")
                if details.get("daily_rejected"):
                    per_model["daily_rejected"] = True
                if service == "groq" and details["kind"] in ("TPD", "RPD"):
                    _remember_limit(service, model, details["kind"], details["limit"])
        if service == "groq":
            limit = _header_number(response, "x-ratelimit-limit-requests")
            remaining = _header_number(response, "x-ratelimit-remaining-requests")
            headers = getattr(response, "headers", {})
            if limit is not None and remaining is not None:
                row["limit_requests"] = limit
                row["remaining_requests"] = remaining
                row["reset_requests"] = headers.get("x-ratelimit-reset-requests")
        _save_usage(data)


def _model_rows(service: str, row: dict, now: float) -> list[dict]:
    """One line per model used today: calls, tokens, the daily limit when the service told it, and whether it works right now."""
    known = _known_limits().get(service, {})
    rows = []
    for model, item in sorted((row.get("models") or {}).items()):
        until = item.get("limited_until")
        retry_active = bool(until) and datetime.fromisoformat(until).timestamp() > now
        limited = retry_active or bool(item.get("daily_rejected"))
        limit = item.get("limit") if item.get("kind") in ("TPD", "RPD") else None
        kind = item.get("kind") if limit else None
        if limit is None and service == "groq" and model in known:
            limit, kind = known[model]["limit"], known[model]["kind"]
        reported = item.get("used_reported") if limited and kind in ("TPD", "RPD") else None
        used = reported if reported is not None else (item.get("tokens", 0) if kind == "TPD" else item.get("ok", 0) if kind == "RPD" else None)
        status = "not_free" if item.get("not_free") else "limited" if limited else "busy" if item.get("busy_at") and (now - datetime.fromisoformat(item["busy_at"]).timestamp()) < 600 else "available"
        rows.append({
            "model": model, "calls": item.get("calls", 0), "ok": item.get("ok", 0), "tokens": item.get("tokens", 0), "status": status,
            "free_again_at": until if retry_active and not item.get("daily_rejected") else None, "limit": limit, "limit_kind": kind, "used": used,
            "remaining": max(0, int(limit) - int(used)) if limit is not None and used is not None else None,
            "usage_reported": reported is not None,
        })
    return rows


def _provider_card(config, usage: dict, service: str, index: int, suffix: str, now: float) -> dict:
    key = getattr(config, f"{service}_api_key{suffix}").strip()
    row = usage.get("providers", {}).get(service, {}).get(str(index), {})
    blocked_until = _blocked.get(key, 0) if key else 0
    exhausted = bool(row.get("exhausted")) or blocked_until > now + 300
    observed = int(row.get("requests", 0))
    limit = row.get("limit_requests") if service == "groq" else None
    remaining = row.get("remaining_requests") if service == "groq" else None
    used = max(0, int(limit) - int(remaining)) if limit is not None and remaining is not None else observed
    exact = limit is not None and int(limit) > 0 and remaining is not None
    percent = min(100, round(used * 100 / int(limit), 1)) if exact else None
    return {
        "key": service,
        "name": "Gemini" if service == "gemini" else "Groq",
        "configured": bool(key),
        "status": "missing" if not key else "exhausted" if exhausted else "healthy",
        "unit": "requests",
        "limit": int(limit) if limit is not None else None,
        "used": used,
        "remaining": int(remaining) if remaining is not None else None,
        "used_percent": percent,
        "observed_requests": observed,
        "successful_requests": int(row.get("successful_requests", 0)),
        "failed_requests": int(row.get("failed_requests", 0)),
        "last_used": row.get("last_used"),
        "last_error": row.get("last_error"),
        "exact": exact,
        "reset_hint": row.get("reset_requests"),
        "models": _model_rows(service, row, now),
        "note": "Gemini daily limits vary by project and model." if service == "gemini" else "Daily request balance from the latest recorded Groq response." if exact else "Balance appears when Groq reports both the limit and remaining requests.",
    }


def _cloudflare_quota_legacy() -> dict:
    """Safe dashboard payload: account IDs are masked and tokens are never returned."""
    config = get_config()
    now = time.time()
    reset = (datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
    with _lock:
        usage = _load_usage()
        accounts = []
        for index, suffix in enumerate(ACCOUNT_SUFFIXES, start=1):
            account = getattr(config, "cloudflare_account_id" + suffix).strip()
            token = getattr(config, "cloudflare_api_token" + suffix).strip()
            row = usage["accounts"].get(account, {}) if account else {}
            used = min(CLOUDFLARE_DAILY_NEURONS, float(row.get("estimated_neurons", 0)))
            blocked_until = _blocked.get(token, 0) if token else 0
            exhausted = bool(row.get("exhausted")) or blocked_until > now + 300
            accounts.append({
                "number": index,
                "configured": bool(account and token),
                "account": f"•••• {account[-6:]}" if account else "Not configured",
                "status": "exhausted" if exhausted else "healthy" if account and token else "missing",
                "daily_neurons": CLOUDFLARE_DAILY_NEURONS,
                "used_neurons": round(used),
                "remaining_neurons": round(max(0.0, CLOUDFLARE_DAILY_NEURONS - used)),
                "used_percent": round(used * 100 / CLOUDFLARE_DAILY_NEURONS, 1),
                "successful_images": int(row.get("successful_images", 0)),
                "failed_requests": int(row.get("failed_requests", 0)),
                "last_used": row.get("last_used"),
                "last_error": row.get("last_error"),
                "is_estimate": not exhausted,
            })
    return {
        "service": "Cloudflare Workers AI",
        "model": config.cloudflare_image_model,
        "date": usage["date"],
        "timezone": "UTC",
        "reset_at": reset.isoformat(),
        "daily_neurons_per_account": CLOUDFLARE_DAILY_NEURONS,
        "accounts": accounts,
        "total": {
            "daily_neurons": round(sum(item["daily_neurons"] for item in accounts if item["configured"])),
            "used_neurons": round(sum(item["used_neurons"] for item in accounts if item["configured"])),
            "remaining_neurons": round(sum(item["remaining_neurons"] for item in accounts if item["configured"])),
            "successful_images": sum(item["successful_images"] for item in accounts),
            "available_accounts": sum(item["status"] == "healthy" for item in accounts),
        },
        "note": "Neuron usage is estimated from Cloudflare's published model pricing and requests observed by this studio today. An exhausted response is exact.",
    }


def cloudflare_quota_status() -> dict:
    """Quota grouped by the accounts, with all three providers inside each profile."""
    base = _cloudflare_quota_legacy()
    config = get_config()
    now = time.time()
    with _lock:
        usage = _load_usage()
        profiles = []
        for index, (suffix, cloudflare) in enumerate(zip(ACCOUNT_SUFFIXES, base["accounts"]), start=1):
            cloud = {
                **cloudflare,
                "key": "cloudflare",
                "name": "Cloudflare",
                "unit": "neurons",
                "limit": cloudflare["daily_neurons"],
                "used": cloudflare["used_neurons"],
                "remaining": cloudflare["remaining_neurons"],
                "exact": not cloudflare["is_estimate"],
                "note": "Estimated from image dimensions and model pricing; an exhausted response is exact.",
            }
            providers = [
                cloud,
                _provider_card(config, usage, "gemini", index, suffix, now),
                _provider_card(config, usage, "groq", index, suffix, now),
            ]
            configured = [item for item in providers if item["configured"]]
            profiles.append({
                "number": index,
                "name": getattr(config, "api_account_name" + suffix).strip() or f"Account {index}",
                "status": "exhausted" if configured and all(item["status"] == "exhausted" for item in configured) else "healthy" if any(item["status"] == "healthy" for item in configured) else "missing",
                "providers": providers,
            })
    return {**base, "profiles": profiles}


def _post(url, *args, **kwargs):
    url = str(url)
    service = _service(url)
    headers = dict(kwargs.get("headers") or {})
    mine = _caller_key(headers)
    if not service or not mine:
        return _original_post(url, *args, **kwargs)
    pool = _keys(service)
    config = get_config()
    key_field = "cloudflare_api_token" if service == "cloudflare" else f"{service}_api_key"
    profile_by_key = {}
    for index, suffix in enumerate(ACCOUNT_SUFFIXES, start=1):
        key = getattr(config, key_field + suffix).strip()
        if key:
            profile_by_key.setdefault(key, index)

    def record(response, account, key, request_url):
        try:
            if service == "cloudflare":
                _record_cloudflare(account, response, request_url, kwargs.get("files"), kwargs.get("json"))
            elif key in profile_by_key:
                _record_provider(service, profile_by_key[key], response, request_url, kwargs.get("json"))
        except (OSError, ValueError):
            log.warning("%s: quota observation could not be saved", service)

    def send_original():
        response = _original_post(url, *args, **kwargs)
        for account, key in pool:
            if key == mine and (service != "cloudflare" or f"/accounts/{account}/" in url):
                record(response, account, key, url)
                break
        return response

    if len(pool) < 2:
        return send_original()

    now = time.time()
    with _lock:
        free = [pair for pair in pool if _blocked.get(pair[1], 0) <= now]
    order = sorted(free, key=lambda pair: pair[1] != mine)  # the caller's own key first if it is still good
    if not order:
        return send_original()  # every account is used up: let the caller see the real answer
    response = None
    for number, (account, key) in enumerate(order):
        send_url, send_headers = (url, headers) if key == mine and (service != "cloudflare" or account in url) else _swap(service, url, headers, account, key)
        response = _original_post(send_url, *args, **{**kwargs, "headers": send_headers})
        record(response, account, key, send_url)
        used_up, daily = _is_quota(service, response)
        if not used_up:
            if key != mine:
                log.info("%s: using backup account #%d", service, pool.index((account, key)) + 1)
            return response
        until = _next_utc_midnight() if service == "cloudflare" else time.time() + (DAILY_BLOCK if daily else MINUTE_BLOCK)
        with _lock:
            _blocked[key] = until
        log.warning("%s: account #%d is out of quota, trying the next one (%d left)", service, pool.index((account, key)) + 1, len(order) - number - 1)
    return response


def install() -> None:
    """Turn the rotation on (once). Safe to call again."""
    global _installed
    if _installed:
        return
    httpx.post = _post  # type: ignore[assignment]
    _installed = True


def reset() -> None:
    """Forget which keys were put aside (used by tests)."""
    with _lock:
        _blocked.clear()
