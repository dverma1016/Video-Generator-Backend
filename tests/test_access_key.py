from fastapi.testclient import TestClient

from app import main

KEY = "studio-secret-for-the-test"


def client_with(monkeypatch, key: str) -> TestClient:
    config = main.get_config().model_copy(update={"api_access_key": key})
    monkeypatch.setattr(main, "get_config", lambda: config)
    return TestClient(main.app)  # not used as a context manager: the startup jobs (schedulers, Supabase sync) stay off


def test_a_locked_api_answers_only_the_studio_frontend(monkeypatch):
    client = client_with(monkeypatch, KEY)
    assert client.get("/api/explainer/options").status_code == 403  # no key
    assert client.get("/api/explainer/options", headers={"X-Studio-Key": "wrong"}).status_code == 403
    assert client.get("/api/explainer/options", headers={"X-Studio-Key": KEY + "x"}).status_code == 403
    assert client.get("/api/explainer/options", headers={"X-Studio-Key": KEY}).status_code == 200
    assert client.get("/api/health").status_code == 200  # the host's health check needs no key
    assert client.get("/api/explainer/options").json() == {"detail": "Forbidden"}


def test_the_browser_preflight_is_not_blocked(monkeypatch):
    client = client_with(monkeypatch, KEY)
    answer = client.options("/api/explainer/options", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert answer.status_code == 200 and answer.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = client.options("/api/explainer/options", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in other.headers  # only the studio's own address is allowed


def test_without_a_key_the_local_setup_works_as_before(monkeypatch):
    client = client_with(monkeypatch, "")
    assert client.get("/api/explainer/options").status_code == 200
