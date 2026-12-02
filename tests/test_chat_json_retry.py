import httpx

from app.services import chat_api


class Reply:
    def __init__(self, status, body):
        self.status_code, self._body, self.headers = status, body, {}
        self.text = str(body)

    def json(self):
        return self._body


def test_broken_json_from_the_service_is_saved_or_asked_again(monkeypatch):
    monkeypatch.setattr(chat_api.time, "sleep", lambda _: None)
    bad = Reply(400, {"error": {"message": "Failed to validate JSON.", "failed_generation": 'x {"a": 1} y'}})
    monkeypatch.setattr(httpx, "post", lambda *a, **k: bad)
    assert chat_api.chat_json("u", "k", "m", "s", "u") == '{"a": 1}'
    replies = [Reply(400, {"error": {"message": "Failed to validate JSON.", "failed_generation": '{"a": "cut'}}), Reply(200, {"choices": [{"message": {"content": '{"ok": true}'}}]})]
    monkeypatch.setattr(httpx, "post", lambda *a, **k: replies.pop(0))
    assert chat_api.chat_json("u", "k", "m", "s", "u") == '{"ok": true}'
