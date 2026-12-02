import httpx
import pytest

from app.config import AppConfig
from app.services import preflight
from app.services.preflight import check_keys, key_status


def _respond(monkeypatch, status=None, error=None):
    def fake_get(url, **kwargs):
        if error:
            raise error
        return httpx.Response(status, request=httpx.Request("GET", url))

    monkeypatch.setattr(preflight.httpx, "get", fake_get)


def test_an_empty_or_rejected_key_is_reported_in_plain_words(monkeypatch):
    assert key_status("openai", "")[0] == "empty"
    _respond(monkeypatch, 401)
    state, detail = key_status("openai", "sk-wrong")
    assert state == "rejected" and "OPENAI_API_KEY" in detail and ".env" in detail
    assert key_status("gemini", "bad")[0] == "rejected"


def test_a_working_key_and_a_busy_service_are_not_treated_as_bad_keys(monkeypatch):
    _respond(monkeypatch, 200)
    assert key_status("gemini", "good")[0] == "ok"
    _respond(monkeypatch, 503)
    assert key_status("gemini", "good")[0] == "ok"  # overloaded is not the key's fault
    _respond(monkeypatch, error=httpx.ConnectError("offline"))
    assert key_status("openai", "good")[0] == "unreachable"


def test_check_keys_stops_a_job_before_any_work_is_done(monkeypatch):
    _respond(monkeypatch, 200)
    check_keys(AppConfig(gemini_api_key="g", openai_api_key="o"))
    _respond(monkeypatch, 401)
    with pytest.raises(RuntimeError, match="rejected"):
        check_keys(AppConfig(gemini_api_key="g", openai_api_key="o"))
    with pytest.raises(RuntimeError, match="empty"):
        check_keys(AppConfig(gemini_api_key="", openai_api_key="o"))
    _respond(monkeypatch, error=httpx.ConnectError("offline"))
    check_keys(AppConfig(gemini_api_key="g", openai_api_key="o"))  # no internet check result must not block the job
