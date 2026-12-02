"""Asking a language model for JSON with a backup: OpenAI first (fast, reliable), then Gemini, then Groq. Used for captions and YouTube details."""
import json
import time
from dataclasses import dataclass

import httpx

from .chat_api import GROQ_URL, OPENAI_URL, chat_json
from .story_agent import StoryAgent


@dataclass(frozen=True)
class Providers:
    """Who may be asked, in order of preference."""

    openai_key: str = ""
    openai_model: str = "gpt-5.4-mini"
    gemini_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    groq_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"


def openai_json(key: str, model: str, system: str, user: str) -> str:
    """One chat completion in JSON mode; the system prompt must say what JSON to return."""
    return chat_json(OPENAI_URL, key, model, system, user, "OpenAI")


def ask_json(providers: Providers, system: str, user: str, schema: dict) -> str:
    """The first provider that answers wins; a failure moves on to the next. Raises if none can answer."""
    asks = []
    note = "\n\nReply with one JSON object only that follows this JSON schema:\n" + json.dumps(schema, ensure_ascii=False)
    if providers.openai_key:
        asks.append(lambda: openai_json(providers.openai_key, providers.openai_model, system + note, user))
    if providers.gemini_key and not (providers.groq_key and time.monotonic() < StoryAgent._gemini_skip_until):
        def gemini() -> str:
            try:
                return StoryAgent(providers.gemini_key, providers.gemini_model)._gemini_json(system, user, schema, temperature=0.3, timeout=300, **({"attempts": 2} if providers.groq_key else {}))
            except RuntimeError:
                if providers.groq_key:
                    StoryAgent._gemini_skip_until = time.monotonic() + 300  # busy or out of quota: skip Gemini for a few minutes while Groq can answer
                raise

        asks.append(gemini)
    if providers.groq_key:
        asks.append(lambda: chat_json(GROQ_URL, providers.groq_key, providers.groq_model, system + note, user, "Groq"))
    if not asks:
        raise RuntimeError("No OPENAI_API_KEY or GEMINI_API_KEY is set")
    last: Exception | None = None
    for ask in asks:
        try:
            return ask()
        except RuntimeError as exc:
            last = exc
    raise RuntimeError(f"No model could answer: {last}")
