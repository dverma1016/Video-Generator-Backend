from types import SimpleNamespace

from app.services import youtube_analytics


def config(tmp_path, connected=False):
    return SimpleNamespace(
        explainer_output_dir=tmp_path / "long",
        output_root=tmp_path / "short",
        clips_output_dir=tmp_path / "clips",
        youtube_client_id="id" if connected else "",
        youtube_client_secret="secret" if connected else "",
        youtube_refresh_token="token" if connected else "",
    )


def test_dashboard_explains_how_to_connect_without_calling_google(tmp_path):
    result = youtube_analytics.dashboard(config(tmp_path))
    assert result["connected"] is False and result["analytics_ready"] is False
    assert "Connect YouTube" in result["message"]


def test_studio_only_metrics_are_kept_locally(tmp_path):
    cfg = config(tmp_path)
    saved = youtube_analytics.save_manual(cfg, "video123", {"impressions": 1200, "ctr": 5.4, "retention_30s": 68, "notes": "new thumbnail"})
    assert saved["ctr"] == 5.4
    assert youtube_analytics.read_manual(cfg)["video123"]["retention_30s"] == 68


def test_windows_sum_counts_and_weight_average_duration():
    rows = [
        {"views": 100, "estimatedMinutesWatched": 500, "averageViewDuration": 120, "averageViewPercentage": 40, "subscribersGained": 3, "subscribersLost": 1, "likes": 8, "comments": 2, "shares": 1},
        {"views": 300, "estimatedMinutesWatched": 1800, "averageViewDuration": 180, "averageViewPercentage": 60, "subscribersGained": 5, "subscribersLost": 0, "likes": 20, "comments": 4, "shares": 3},
    ]
    result = youtube_analytics._window(rows, 7)
    assert result["views"] == 400 and result["watch_hours"] == 38.3
    assert result["average_view_duration"] == 165 and result["average_percentage_viewed"] == 55
    assert result["subscribers"] == 7


def test_a_switched_off_google_api_is_explained_with_its_enable_link():
    from app.services.youtube_analytics import friendly_error

    raw = ("YouTube Analytics API has not been used in project 792457247538 before or it is disabled. Enable it by visiting "
           "https://console.developers.google.com/apis/api/youtubeanalytics.googleapis.com/overview?project=792457247538 then retry.")
    text = friendly_error(403, raw, raw)
    assert "YouTube Analytics API is switched off" in text and "ENABLE" in text and "overview?project=792457247538" in text and "not a bug" in text
    assert "scripts" in friendly_error(403, "Request had insufficient authentication scopes.", "") and friendly_error(500, "boom", "").startswith("YouTube analytics request failed (500)")
