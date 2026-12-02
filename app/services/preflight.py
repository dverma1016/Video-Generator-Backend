"""Quick checks that the API keys work, so a job fails in seconds instead of after the story and voice are already done."""
import httpx

from ..config import AppConfig


def key_status(provider: str, key: str) -> tuple[str, str]:
    """('ok' | 'empty' | 'rejected' | 'unreachable', plain-language detail). Overload or network trouble never counts as a bad key."""
    env = "OPENAI_API_KEY" if provider == "openai" else "GEMINI_API_KEY"
    if not key:
        return "empty", f"{env} is empty in .env"
    try:
        if provider == "openai":
            response = httpx.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"}, timeout=15)
        else:
            response = httpx.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", headers={"x-goog-api-key": key}, timeout=15)
    except httpx.HTTPError as exc:
        return "unreachable", f"could not reach {provider}: {exc}"
    if response.status_code in (400, 401, 403):
        return "rejected", f"{env} was rejected by {provider} ({response.status_code}). Put a valid key in .env and press Retry"
    return "ok", f"{env} works"


def check_keys(config: AppConfig) -> None:
    """Raise a clear error when a key the pipeline needs is missing or rejected."""
    needed = [("gemini", config.gemini_api_key)]
    if config.image_mode == "api":
        needed.append(("openai", config.openai_api_key))
    for provider, key in needed:
        state, detail = key_status(provider, key)
        if state in ("empty", "rejected"):
            raise RuntimeError(detail)
