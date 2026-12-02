import httpx
import pytest

from app.services import youtube_upload


def fake_youtube(monkeypatch, size, fail_on=None):
    """A YouTube that keeps what it was sent: answers 308 (with the Range it holds) until the last byte, then 200 with the video id."""
    state = {"held": 0, "calls": [], "failed": False}

    def put(url, content=None, headers=None, timeout=None):
        headers = headers or {}
        state["calls"].append(headers.get("Content-Range"))
        spec = headers.get("Content-Range", "")
        if spec.startswith("bytes */"):  # "where are you?"
            return httpx.Response(308, headers={"Range": f"bytes=0-{state['held'] - 1}"} if state["held"] else {})
        first, last = (int(n) for n in spec.split(" ")[1].split("/")[0].split("-"))
        if fail_on is not None and first == fail_on and not state["failed"]:
            state["failed"] = True
            return httpx.Response(503, text="try again")
        assert first == state["held"], "a chunk must start where YouTube stopped"
        state["held"] = last + 1
        if state["held"] >= size:
            return httpx.Response(200, json={"id": "abc123"})
        return httpx.Response(308, headers={"Range": f"bytes=0-{last}"})

    monkeypatch.setattr(httpx, "put", put)
    monkeypatch.setattr(youtube_upload.time, "sleep", lambda s: None)
    return state


def test_the_video_goes_up_in_chunks_and_the_progress_is_reported(tmp_path, monkeypatch):
    video = tmp_path / "final.mp4"
    video.write_bytes(b"x" * 1_000_000)
    monkeypatch.setattr(youtube_upload, "CHUNK", 262_144)
    state = fake_youtube(monkeypatch, 1_000_000)
    seen = []
    real = youtube_upload._track

    def spy(key, **changes):
        real(key, **changes)
        seen.append(youtube_upload.progress(key)["percent"])

    monkeypatch.setattr(youtube_upload, "_track", spy)
    youtube_upload._progress["t:1"] = {"state": "uploading", "sent": 0, "total": 1_000_000, "started": youtube_upload.time.monotonic()}
    assert youtube_upload._send("https://upload", video, 1_000_000, "t:1")["id"] == "abc123"
    assert len(state["calls"]) == 4 and seen[-1] == 100.0 and seen == sorted(seen) and 26 < seen[0] < 27  # 262144 of 1000000


def test_a_failed_chunk_continues_from_where_youtube_stopped(tmp_path, monkeypatch):
    video = tmp_path / "final.mp4"
    video.write_bytes(b"x" * 1_000_000)
    monkeypatch.setattr(youtube_upload, "CHUNK", 262_144)
    state = fake_youtube(monkeypatch, 1_000_000, fail_on=262_144)
    youtube_upload._progress["t:2"] = {"state": "uploading", "sent": 0, "total": 1_000_000, "started": youtube_upload.time.monotonic()}
    assert youtube_upload._send("https://upload", video, 1_000_000, "t:2")["id"] == "abc123"
    assert any(call.startswith("bytes */") for call in state["calls"])  # it asked where YouTube was before going on


def test_a_refused_chunk_is_an_error_not_an_endless_retry(tmp_path, monkeypatch):
    video = tmp_path / "final.mp4"
    video.write_bytes(b"x" * 300_000)
    monkeypatch.setattr(youtube_upload, "CHUNK", 262_144)
    monkeypatch.setattr(httpx, "put", lambda *a, **k: httpx.Response(403, text="forbidden"))
    with pytest.raises(RuntimeError, match="403"):
        youtube_upload._send("https://upload", video, 300_000, "t:3")


def test_progress_of_an_upload_that_never_started_is_empty():
    assert youtube_upload.progress("long:nothing")["state"] == "none"
