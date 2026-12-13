import httpx

from app.services import reference_image, stock_video


def test_coverr_fallback_filters_ai_and_premium_clips(tmp_path, monkeypatch):
    def pixabay_unavailable(*args, **kwargs):
        raise RuntimeError("Pixabay refused the search (429)")

    base = {
        "slug": "lake", "title": "Clouds over a lake", "max_width": 1920, "max_height": 1080,
        "duration": "10.2", "is_ai_generated": False, "is_premium": False,
        "urls": {"mp4_download": "https://cdn.coverr.co/example.mp4"},
    }

    def coverr_response(url, **kwargs):
        assert kwargs["headers"] == {"x-api-key": "configured"}
        return httpx.Response(200, json={"hits": [
            {**base, "id": "ai", "is_ai_generated": True},
            {**base, "id": "paid", "is_premium": True},
            {**base, "id": "sponsored", "is_sponsored": True},
            {**base, "id": "real"},
        ]})

    def download(url, destination, key, asset_id):
        assert (key, asset_id) == ("configured", "real")
        destination.write_bytes(b"clip")

    monkeypatch.setattr(stock_video, "search", pixabay_unavailable)
    monkeypatch.setattr(stock_video.httpx, "get", coverr_response)
    monkeypatch.setattr(stock_video, "_download", download)
    result = stock_video.fetch("configured", "lake", tmp_path / "lake.mp4", coverr_key="configured")
    assert result["source"] == "coverr"
    assert result["page"] == "https://coverr.co/videos/lake"
    assert "cdn.coverr.co" not in (tmp_path / "lake.json").read_text(encoding="utf-8")


def test_reference_source_switches_and_license_gate(monkeypatch):
    def disabled(*args):
        raise AssertionError("a disabled source should not be called")

    def openverse(words, licenses):
        assert licenses == {"cc0"}
        return [
            {"title": "Lake", "license": "by-nc", "url": "https://invalid.example/lake.jpg"},
            {"title": "Lake", "license": "cc0", "url": "https://example.org/lake.jpg"},
        ]

    monkeypatch.setattr(reference_image, "_commons", disabled)
    monkeypatch.setattr(reference_image, "_pixabay", disabled)
    monkeypatch.setattr(reference_image, "_openverse", openverse)
    hit = reference_image.search("lake", pixabay_key="configured", licenses=frozenset({"cc0", "by-nc"}), wikimedia=False)
    assert hit["license"] == "cc0"
    assert reference_image.search("lake", wikimedia=False, openverse=False) is None
