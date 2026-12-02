import httpx

from app import config as config_module
from app.services import keypool


class Reply:
    def __init__(self, status: int, text: str = "") -> None:
        self.status_code, self.text = status, text


def _setup(monkeypatch, usage_file, **fields):
    cfg = config_module.get_config()
    for name in [f"{n}{s}" for n in ("gemini_api_key", "groq_api_key", "cloudflare_account_id", "cloudflare_api_token") for s in keypool.ACCOUNT_SUFFIXES]:
        monkeypatch.setattr(cfg, name, fields.get(name, ""))
    keypool.reset()
    monkeypatch.setattr(keypool, "USAGE_FILE", usage_file)
    sent: list[tuple[str, dict]] = []
    return sent


def test_gemini_moves_to_next_key_and_remembers(monkeypatch, tmp_path):
    sent = _setup(monkeypatch, tmp_path / "quota.json", gemini_api_key="k1", gemini_api_key_2="k2", gemini_api_key_3="k3")

    def fake(url, **kw):
        sent.append((url, kw["headers"]))
        return Reply(429, "RESOURCE_EXHAUSTED") if kw["headers"]["x-goog-api-key"] == "k1" else Reply(200, "ok")

    monkeypatch.setattr(keypool, "_original_post", fake)
    url = "https://generativelanguage.googleapis.com/v1beta/models/m:generateContent"
    assert keypool._post(url, headers={"x-goog-api-key": "k1"}).status_code == 200
    assert [h["x-goog-api-key"] for _, h in sent] == ["k1", "k2"]
    sent.clear()
    keypool._post(url, headers={"x-goog-api-key": "k1"})  # k1 is put aside: goes straight to k2
    assert [h["x-goog-api-key"] for _, h in sent] == ["k2"]


def test_cloudflare_swaps_account_and_token(monkeypatch, tmp_path):
    sent = _setup(monkeypatch, tmp_path / "quota.json", cloudflare_account_id="a1", cloudflare_api_token="t1", cloudflare_account_id_2="a2", cloudflare_api_token_2="t2")

    def fake(url, **kw):
        sent.append((url, kw["headers"]))
        return Reply(429, '{"code": 4006, "message": "daily free allocation"}') if "/a1/" in url else Reply(200, "ok")

    monkeypatch.setattr(keypool, "_original_post", fake)
    url = "https://api.cloudflare.com/client/v4/accounts/a1/ai/run/@cf/x"
    assert keypool._post(url, headers={"Authorization": "Bearer t1"}, files={}).status_code == 200
    assert sent[1][0].endswith("/accounts/a2/ai/run/@cf/x") and sent[1][1]["Authorization"] == "Bearer t2"
    status = keypool.cloudflare_quota_status()
    assert status["accounts"][0]["status"] == "exhausted"
    assert status["accounts"][1]["successful_images"] == 1
    assert status["accounts"][0]["account"].endswith("a1")


def test_all_used_up_returns_last_answer_and_single_key_untouched(monkeypatch, tmp_path):
    sent = _setup(monkeypatch, tmp_path / "quota.json", groq_api_key="g1", groq_api_key_2="g2")
    monkeypatch.setattr(keypool, "_original_post", lambda url, **kw: Reply(429, "rate"))
    url = "https://api.groq.com/openai/v1/chat/completions"
    assert keypool._post(url, headers={"Authorization": "Bearer g1"}).status_code == 429
    _setup(monkeypatch, tmp_path / "quota.json", groq_api_key="g1")
    calls = []
    monkeypatch.setattr(keypool, "_original_post", lambda url, **kw: calls.append(1) or Reply(429, "rate"))
    keypool._post(url, headers={"Authorization": "Bearer g1"})
    assert calls == [1]
    assert httpx.post is not None


def test_the_quota_page_shows_each_model_with_its_daily_limit_and_when_it_works_again(monkeypatch, tmp_path):
    sent = _setup(monkeypatch, tmp_path / "quota.json", groq_api_key="g1", groq_api_key_2="g2")
    monkeypatch.setattr(keypool, "KNOWN_LIMITS_FILE", tmp_path / "limits.json")
    tpd = '{"error":{"message":"Rate limit reached for model `qwen/vision` on tokens per day (TPD): Limit 200000, Used 199892, Requested 2085. Please try again in 14m14.064s."}}'

    class Ok(Reply):
        def json(self):
            return {"usage": {"total_tokens": 2300}}

    monkeypatch.setattr(keypool, "_original_post", lambda url, **kw: Reply(429, tpd) if kw["headers"]["Authorization"] == "Bearer g1" else Ok(200, "ok"))
    url = "https://api.groq.com/openai/v1/chat/completions"
    assert keypool._post(url, headers={"Authorization": "Bearer g1"}, json={"model": "qwen/vision"}).status_code == 200
    profiles = keypool.cloudflare_quota_status()["profiles"]
    first = next(p for p in profiles[0]["providers"] if p["key"] == "groq")["models"][0]
    second = next(p for p in profiles[1]["providers"] if p["key"] == "groq")["models"][0]
    assert first["model"] == "qwen/vision" and first["status"] == "limited" and first["limit"] == 200000 and first["remaining"] == 108 and first["free_again_at"]
    assert second["status"] == "available" and second["tokens"] == 2300 and second["limit"] == 200000 and second["remaining"] == 197700  # the limit learnt from account 1 is shown for account 2 too


def test_gemini_daily_quota_is_specific_to_the_model_and_identity(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path / "quota.json", gemini_api_key="k1", gemini_api_key_2="k2")
    url = "https://generativelanguage.googleapis.com/v1beta/models/flash:generateContent"
    keypool._record_provider("gemini", 1, httpx.Response(429, json={"error": {"details": [
        {"violations": [
            {"quotaId": "GenerateRequestsPerMinute", "quotaValue": "10"},
            {"quotaId": "GenerateRequestsPerDay", "quotaValue": "100"},
        ]},
    ]}}), url)
    keypool._record_provider("gemini", 2, httpx.Response(200, json={}), url)
    first, second = [profile["providers"][1]["models"][0] for profile in keypool.cloudflare_quota_status()["profiles"][:2]]
    assert (first["limit"], first["used"], first["remaining"], first["usage_reported"]) == (100, 100, 0, True)
    assert second["limit"] is None and second["used"] is None and second["ok"] == 1


def test_groq_percentage_requires_a_complete_header_snapshot(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path / "quota.json", groq_api_key="g1")
    keypool._record_provider("groq", 1, httpx.Response(200, headers={"x-ratelimit-limit-requests": "10"}))
    assert keypool.cloudflare_quota_status()["profiles"][0]["providers"][2]["used_percent"] is None
    keypool._record_provider("groq", 1, httpx.Response(200, headers={
        "x-ratelimit-limit-requests": "10", "x-ratelimit-remaining-requests": "7",
    }))
    provider = keypool.cloudflare_quota_status()["profiles"][0]["providers"][2]
    assert (provider["used"], provider["limit"], provider["remaining"], provider["used_percent"]) == (3, 10, 7, 30)


def test_single_key_records_usage_under_its_configured_identity(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path / "quota.json", groq_api_key_3="g3")
    monkeypatch.setattr(keypool, "_original_post", lambda *args, **kwargs: httpx.Response(200, json={}, headers={
        "x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": "60",
    }))
    keypool._post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": "Bearer g3"}, json={"model": "model"})
    profiles = keypool.cloudflare_quota_status()["profiles"]
    assert profiles[0]["providers"][2]["used_percent"] is None
    assert profiles[2]["providers"][2]["used_percent"] == 40
