import pytest

from app.services import clipper


def _words(text: str, start: float = 0.0, step: float = 0.4) -> list[dict]:
    return [{"w": word, "s": round(start + i * step, 2), "e": round(start + i * step + 0.3, 2)} for i, word in enumerate(text.split())]


def _clip_state(**extra):
    return {"source_type": "path", "source_kind": "own", "credit": "", "uploads": {}, "clips": [], **extra}


def test_analyze_video_reads_the_topic_and_outline_and_ignores_unusable_answers(monkeypatch):
    lines = [{"s": 0.0, "e": 5.0, "text": "aaj hum paneer butter masala banayenge"}, {"s": 60.0, "e": 65.0, "text": "ab gravy banate hain"}]
    answer = '{"topic": "Paneer butter masala recipe", "kind": "recipe", "summary": "A dish is cooked.", "outline": [{"start": 60, "section": "Making the gravy"}, {"start": 0, "section": "Intro"}, {"bad": 1}]}'
    monkeypatch.setattr(clipper, "chat_json", lambda *a, **k: answer)
    context = clipper.analyze_video("key", "model", lines)
    assert context["topic"] == "Paneer butter masala recipe" and [p["section"] for p in context["outline"]] == ["Intro", "Making the gravy"]
    assert "Paneer butter masala recipe" in clipper.context_text(context) and "from 60s: Making the gravy" in clipper.context_text(context)
    monkeypatch.setattr(clipper, "chat_json", lambda *a, **k: "not json")
    assert clipper.analyze_video("key", "model", lines) == {} and clipper.context_text({}) == ""


def test_the_moment_finder_is_told_what_the_whole_video_is_about(monkeypatch):
    seen = []
    monkeypatch.setattr(clipper, "chat_json", lambda url, key, model, system, user, name: seen.append(system) or '{"clips": [{"start": 0, "end": 30, "title": "t", "hook": "h", "label": "Paneer Butter Masala: gravy", "score": 8}]}')
    lines = [{"s": float(i * 5), "e": float(i * 5 + 4), "text": f"line {i}"} for i in range(8)]
    found = clipper.find_moments("key", "model", lines, 20, 60, context={"topic": "Paneer butter masala recipe", "kind": "recipe", "summary": "", "outline": []})
    assert "Paneer butter masala recipe" in seen[0] and found[0]["label"] == "Paneer Butter Masala: gravy"


def test_the_label_is_drawn_in_a_top_box_the_whole_clip(tmp_path):
    out = tmp_path / "c.ass"
    clipper.write_captions([], 0.0, 30.0, out, 720, 1280, label="Paneer Butter Masala: gravy")
    text = out.read_text(encoding="utf-8-sig")
    assert "Style: Label" in text and ",Label,,0,0,0,,Paneer Butter Masala: gravy" in text and "0:00:30.00" in text
    clipper.write_captions([], 0.0, 30.0, out, 720, 1280)
    assert ",Label,,0,0,0," not in out.read_text(encoding="utf-8-sig")


def test_transcript_lines_break_on_pauses_and_sentences():
    words = _words("Hello there my friend. This is a second sentence here") 
    lines = clipper.transcript_lines(words)
    assert len(lines) == 2 and lines[0]["text"].endswith("friend.")


def test_choose_clips_snaps_to_words_skips_overlaps_and_keeps_video_order():
    words = _words(" ".join(f"w{i}" for i in range(400)))  # 400 words, 0.4 s apart = 160 s
    found = [
        {"start": 10.0, "end": 45.0, "title": "a", "hook": "", "score": 9, "why": ""},
        {"start": 30.0, "end": 65.0, "title": "overlaps a", "hook": "", "score": 7, "why": ""},
        {"start": 90.0, "end": 100.0, "title": "too short", "hook": "", "score": 8, "why": ""},
        {"start": 100.0, "end": 140.0, "title": "b", "hook": "", "score": 6, "why": ""},
    ]
    chosen = clipper.choose_clips(found, words, 25, 58, 5, 160.0)
    assert [c["title"] for c in chosen] == ["a", "b"]
    assert chosen[0]["start"] <= 10.0 and chosen[0]["end"] >= 45.0 - 0.5


def test_captions_are_relative_to_the_clip_start(tmp_path):
    words = _words("one two three four five six", start=20.0)
    target = tmp_path / "c.ass"
    clipper.write_captions(words, 20.0, 23.0, target, 720, 1280)
    text = target.read_text(encoding="utf-8-sig")
    assert "Dialogue: 0,0:00:00.00" in text and "one" in text


def test_clip_ids_are_dated_serials(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config.get_config(), "clips_output_dir", tmp_path)
    first = clipper.new_clip_id()
    (tmp_path / first).mkdir()
    second = clipper.new_clip_id()
    assert first.endswith("_001") and second.endswith("_002")
    with pytest.raises(ValueError):
        clipper.clip_dir("../escape")


def _project(tmp_path, monkeypatch, **extra):
    from app import config

    monkeypatch.setattr(config.get_config(), "clips_output_dir", tmp_path)
    monkeypatch.setattr(config.get_config(), "groq_api_key", "key")
    source = tmp_path / "talk.mp4"
    source.write_bytes(b"x")
    clip_id = clipper.new_clip_id()
    clipper.clip_dir(clip_id).mkdir()
    clipper.write_state(clip_id, id=clip_id, title="Talk", status="queued", source_type="path", source_kind="own", source_path=str(source), count=2, language="en",
                        auto_approve=False, moments_approved=False, clips_approved=False, clips=[], moments=[], **{"credit": "", **extra})
    words = _words(" ".join(f"w{i}" for i in range(400)))  # 160 seconds of speech
    monkeypatch.setattr(clipper, "probe", lambda *a, **k: {"duration": 160.0, "width": 1920, "height": 1080})
    monkeypatch.setattr(clipper, "_run", lambda *a, **k: None)
    monkeypatch.setattr(clipper, "transcribe", lambda *a, **k: words)
    monkeypatch.setattr(clipper, "rank_moments", lambda key, model, pool, words, count, **k: pool[:count])
    monkeypatch.setattr(clipper, "analyze_video", lambda *a, **k: {"topic": "A talk", "kind": "other", "summary": "", "outline": []})
    monkeypatch.setattr(clipper, "find_moments", lambda *a, **k: [{"start": 10.0, "end": 45.0, "title": "a", "hook": "h", "score": 9, "why": ""}, {"start": 100.0, "end": 140.0, "title": "b", "hook": "", "score": 6, "why": ""}])
    rendered = []

    def fake_render(ffmpeg, source, info, clip, words, destination, *args, **kwargs):
        destination.write_bytes(b"clip")
        rendered.append(clip["id"])

    monkeypatch.setattr(clipper, "render_clip", fake_render)
    monkeypatch.setattr(clipper, "start", lambda *a, **k: True)
    return clip_id, rendered


def test_the_moments_wait_for_approval_then_the_shorts_wait_for_a_second_one(tmp_path, monkeypatch):
    clip_id, rendered = _project(tmp_path, monkeypatch)
    clipper.run(clip_id)
    state = clipper.read_state(clip_id)
    assert state["status"] == "awaiting_approval" and state["gate"] == "moments" and rendered == [] and len(state["moments"]) == 2
    assert state["moments"][0]["text"].startswith("w")  # the page shows the words of every moment

    clipper.update_moments(clip_id, [{**state["moments"][0], "title": "My own title", "start": 12.0}, {**state["moments"][1], "keep": False}])
    clipper.approve(clip_id)
    clipper.run(clip_id)
    state = clipper.read_state(clip_id)
    assert rendered == [1] and state["status"] == "awaiting_approval" and state["gate"] == "clips" and [c["title"] for c in state["clips"]] == ["My own title"]

    clipper.approve(clip_id)
    clipper.run(clip_id)
    assert clipper.read_state(clip_id)["status"] == "completed" and rendered == [1]  # nothing was cut twice

    clipper.redo_clip(clip_id, 1, 20.0, 60.0)  # new times for one Short: only that one is cut again
    clipper.run(clip_id)
    state = clipper.read_state(clip_id)
    assert rendered == [1, 1] and state["clips"][0]["start"] == 20.0 and state["gate"] == "clips"


def test_the_user_can_add_a_moment_and_wrong_lengths_are_refused(tmp_path, monkeypatch):
    clip_id, _ = _project(tmp_path, monkeypatch)
    clipper.run(clip_id)
    moments = clipper.read_state(clip_id)["moments"]
    clipper.update_moments(clip_id, [*moments, {"id": 0, "start": 60.0, "end": 90.0, "title": "Mine"}])
    mine = [m for m in clipper.read_state(clip_id)["moments"] if m["title"] == "Mine"][0]
    assert mine["id"] == 3 and mine["why"] == "chosen by you"
    with pytest.raises(ValueError):
        clipper.update_moments(clip_id, [{**moments[0], "start": 10.0, "end": 12.0}])
    with pytest.raises(ValueError):
        clipper.update_moments(clip_id, [{**m, "keep": False} for m in moments])


def test_pause_stops_at_a_safe_point_and_the_user_pause_is_never_undone_by_the_scheduler(tmp_path, monkeypatch):
    clip_id, _ = _project(tmp_path, monkeypatch, pause_requested=True)
    clipper.run(clip_id)
    state = clipper.read_state(clip_id)
    assert state["status"] == "paused" and state["manual_pause"] is True and state["pause_requested"] is False
    started = []
    monkeypatch.setattr(clipper, "start", lambda cid: started.append(cid) or True)
    assert clipper.resume_due() == [] and started == []
    clipper.resume(clip_id)
    assert started == [clip_id] and clipper.read_state(clip_id)["manual_pause"] is False


def test_a_groq_limit_pauses_by_itself_and_continues_later_without_repeating_work(tmp_path, monkeypatch):
    clip_id, _ = _project(tmp_path, monkeypatch)

    def busy(*args, **kwargs):
        raise RuntimeError("Transcription failed after retries: 429: rate limit")

    monkeypatch.setattr(clipper, "transcribe", busy)
    clipper.run(clip_id)
    state = clipper.read_state(clip_id)
    assert state["status"] == "paused" and state["resume_after"] and state["manual_pause"] is False
    clipper.write_state(clip_id, resume_after="2000-01-01T00:00:00+00:00")  # the limit has come back
    started = []
    monkeypatch.setattr(clipper, "start", lambda cid: started.append(cid) or True)
    assert clipper.resume_due() == [clip_id]


def test_studio_videos_are_listed_and_hindi_videos_get_a_hindi_transcript(tmp_path, monkeypatch):
    from app import config

    cfg = config.get_config()
    monkeypatch.setattr(cfg, "explainer_output_dir", tmp_path / "long")
    monkeypatch.setattr(cfg, "output_root", tmp_path / "short")
    (tmp_path / "long" / "2026-11-02_001").mkdir(parents=True)
    (tmp_path / "long" / "2026-11-02_001" / "final.mp4").write_bytes(b"x")
    (tmp_path / "long" / "2026-11-02_001" / "state.json").write_text('{"title": "Heart video"}', encoding="utf-8")
    (tmp_path / "long" / "2026-11-03_001").mkdir()  # not finished: no final.mp4
    assert [(v["kind"], v["title"]) for v in clipper.studio_videos()] == [("long", "Heart video")]
    assert clipper.studio_path("long", "2026-11-02_001").name == "final.mp4"
    with pytest.raises(ValueError):
        clipper.studio_path("long", "../x")
    assert clipper.language_for("long", "") in ("hi", "en") and clipper.language_for("", "hi") == "hi"


def test_captions_sit_in_the_band_under_a_wide_video_not_on_it(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr(clipper, "_run", lambda *a, **k: None)
    monkeypatch.setattr(clipper, "write_captions", lambda *a, **k: captured.update(k))
    clip = {"start": 0.0, "end": 30.0}
    clipper.render_clip("ffmpeg", tmp_path / "s.mp4", {"width": 1920, "height": 1080}, clip, [], tmp_path / "c.mp4", "720x1280", "blur", tmp_path)
    free = 1280 - (1280 + 720 * 1080 / 1920) / 2  # the blurred band under the picture
    assert captured["margin_bottom"] == round(free * 0.5) and 150 < captured["margin_bottom"] < free
    clipper.render_clip("ffmpeg", tmp_path / "s.mp4", {"width": 1080, "height": 1920}, clip, [], tmp_path / "c.mp4", "720x1280", "blur", tmp_path)
    assert captured["margin_bottom"] is None  # a vertical video has no band: the default low place


def test_a_short_is_uploaded_once_with_the_right_ai_label(tmp_path, monkeypatch):
    from app.services import youtube_upload

    clip_id, rendered = _project(tmp_path, monkeypatch)
    clipper.run(clip_id)
    clipper.approve(clip_id)
    clipper.run(clip_id)
    sent = []

    def fake_upload(config, video, title, description, tags, **kwargs):
        sent.append({"title": title, "description": description, **kwargs})
        return {"id": "abc", "url": "https://www.youtube.com/watch?v=abc", "privacy": "private", "note": ""}

    monkeypatch.setattr(youtube_upload, "upload", fake_upload)
    first = clipper.read_state(clip_id)["clips"][0]
    defaults = clipper.default_publish(first, clipper.read_state(clip_id))
    assert defaults["title"].endswith("#Shorts") and "shorts" in defaults["tags"]
    clipper.write_state(clip_id, status="awaiting_approval")
    result = clipper.upload_short(clip_id, first["id"], defaults["title"], "My text", defaults["tags"], "private", None)
    assert result["id"] == "abc" and sent[0]["description"] == "My text"
    assert sent[0]["synthetic"] is False  # a real recording is not 'AI-made'; only the studio's own cartoon videos are
    assert clipper.upload_short(clip_id, first["id"], "other", "x", [], None, None)["id"] == "abc" and len(sent) == 1  # never twice
    with pytest.raises(ValueError):
        clipper.upload_short(clip_id, 99, "t", "d", [], None, None)


def test_thumbnail_words_are_short_big_lines_with_an_accent_on_the_last(tmp_path):
    assert clipper.thumbnail_text("Kiss sirf romance nahi, 5000 saal ka secret! #Shorts") == "KISS SIRF ROMANCE NAHI, 5000"
    assert clipper.thumbnail_lines("ONE TWO") == ["ONE TWO"]
    assert clipper.thumbnail_lines("A B C D E") == ["A B", "C D", "E"] and len(clipper.thumbnail_lines("A B C D")) == 2
    ass = clipper.thumbnail_ass("KISS SIRF ROMANCE NAHI", 720, 1280, 437.0, 0)
    assert "PlayResY: 1280" in ass and r"\N" in ass and "Anton" in ass and "&H0000E5FF&" in ass
    assert "Poppins Black" in clipper.thumbnail_ass("दिल कैसे काम करता है", 720, 1280, 437.0, 1)


def test_the_chosen_thumbnail_goes_to_youtube_with_the_short(tmp_path, monkeypatch):
    from app.services import youtube_upload

    clip_id, _ = _project(tmp_path, monkeypatch)
    clipper.run(clip_id)
    clipper.approve(clip_id)
    clipper.run(clip_id)
    first = clipper.read_state(clip_id)["clips"][0]
    for number in (1, 2, 3):
        (clipper.clip_dir(clip_id) / clipper.thumb_name(first["id"], number)).write_bytes(b"jpg")
    clipper.write_state(clip_id, status="awaiting_approval", thumbs={str(first["id"]): {"text": "T", "choice": 1, "count": 3, "version": 1}})
    assert clipper.choose_thumbnail(clip_id, first["id"], 3)["choice"] == 3
    with pytest.raises(ValueError):
        clipper.choose_thumbnail(clip_id, first["id"], 4)
    sent = []
    monkeypatch.setattr(youtube_upload, "upload", lambda *a, **k: sent.append(k["thumbnail"]) or {"id": "x", "url": "u", "privacy": "private", "note": ""})
    clipper.upload_short(clip_id, first["id"], "Title", "d", [], "private", None)
    assert sent[0].name == "thumb_01_3.jpg"
    clipper.redo_clip(clip_id, first["id"])  # cut again: the thumbnails belong to the old cut
    assert not list(clipper.clip_dir(clip_id).glob("thumb_*")) and "thumbs" in clipper.read_state(clip_id)


def test_a_clip_project_can_be_cancelled_while_it_works_continued_and_deleted(tmp_path, monkeypatch):
    clip_id, rendered = _project(tmp_path, monkeypatch)
    clipper.write_state(clip_id, status="running")
    assert clipper.cancel(clip_id)["cancel_requested"] is True
    with pytest.raises(ValueError):  # a working project cannot be deleted
        clipper.delete(clip_id)
    clipper.run(clip_id)  # the job reaches its first safe point and stops there
    state = clipper.read_state(clip_id)
    assert state["status"] == "cancelled" and not state["cancel_requested"] and rendered == []
    clipper.resume(clip_id)  # Continue clears the cancel (start is faked here)
    assert clipper.read_state(clip_id)["cancel_requested"] is False
    folder = clipper.clip_dir(clip_id)
    clipper.write_state(clip_id, status="cancelled")
    clipper.delete(clip_id)
    assert not folder.exists() and (tmp_path / "talk.mp4").is_file()  # the user's own video file is never touched


def test_a_waiting_clip_project_is_cancelled_at_once_and_an_uploaded_copy_is_removed_with_it(tmp_path, monkeypatch):
    clip_id, _ = _project(tmp_path, monkeypatch)
    uploaded = clipper.upload_dir() / "abc.mp4"
    uploaded.write_bytes(b"x")
    clipper.write_state(clip_id, status="awaiting_approval", gate="moments", source_path=str(uploaded))
    assert clipper.cancel(clip_id)["status"] == "cancelled"
    clipper.delete(clip_id)
    assert not uploaded.exists()


def _spoken(sentences: list[str], gap: float = 0.8) -> list[dict]:
    """Words of whole sentences, 0.3 s per word, with a pause between sentences."""
    words, at = [], 0.0
    for sentence in sentences:
        for word in sentence.split():
            words.append({"w": word, "s": round(at, 2), "e": round(at + 0.3, 2)})
            at += 0.35
        at += gap
    return words


def test_a_clip_never_opens_or_closes_in_the_middle_of_a_sentence():
    sentences = [f"this is sentence number {i} about the gravy" for i in range(30)]
    words = _spoken(sentences)
    first = next(i for i, w in enumerate(words) if w["s"] >= 20.0)  # the model started inside a sentence
    last = next(i for i, w in enumerate(words) if w["e"] >= 50.0)
    begin, finish = clipper.snap_to_sentences(words, first, last)
    assert clipper._sentence_start(words, begin) and clipper._sentence_end(words, finish) and begin <= first and finish >= last
    chosen = clipper.choose_clips([{"start": words[first]["s"], "end": words[last]["e"], "title": "x", "hook": "", "score": 8, "why": ""}], words, 25, 58, 3, 400.0)
    assert len(chosen) == 1 and chosen[0]["start"] <= words[first]["s"] and chosen[0]["end"] >= words[last]["e"]


def test_nearly_silent_stretches_are_not_clips():
    words = [{"w": "hm", "s": float(i * 3), "e": i * 3 + 0.3} for i in range(40)]  # a word every 3 seconds
    assert clipper.choose_clips([{"start": 0.0, "end": 40.0, "title": "x", "hook": "", "score": 9, "why": ""}], words, 25, 58, 3, 120.0) == []


def test_the_final_ranking_drops_incomplete_clips_and_falls_back_when_the_answer_is_bad(monkeypatch):
    words = _words(" ".join(f"w{i}" for i in range(400)))
    pool = [{"start": 10.0, "end": 45.0, "title": "a", "hook": "", "score": 9, "why": ""}, {"start": 60.0, "end": 95.0, "title": "b", "hook": "", "score": 8, "why": ""}, {"start": 100.0, "end": 140.0, "title": "c", "hook": "", "score": 7, "why": ""}]
    monkeypatch.setattr(clipper, "chat_json", lambda *a, **k: '{"ranking": [{"id": 1, "score": 3, "why": "starts mid-thought"}, {"id": 2, "score": 9, "why": "full step"}, {"id": 3, "score": 7, "why": "ok"}]}')
    kept = clipper.rank_moments("k", "m", pool, words, 2)
    assert [c["title"] for c in kept] == ["b", "c"] and kept[0]["why"] == "full step" and kept[0]["score"] == 9
    assert [c["title"] for c in clipper.rank_moments("k", "m", pool, words, 1)] == ["b"]
    monkeypatch.setattr(clipper, "chat_json", lambda *a, **k: '{"ranking": [{"id": 1, "score": 1}, {"id": 2, "score": 2}, {"id": 3, "score": 1}]}')
    assert [c["title"] for c in clipper.rank_moments("k", "m", pool, words, 3)] == ["b"]  # nothing is good: the least bad one is still given
    monkeypatch.setattr(clipper, "chat_json", lambda *a, **k: "not json")
    assert [c["title"] for c in clipper.rank_moments("k", "m", pool, words, 2)] == ["a", "b"]  # the first scores decide
