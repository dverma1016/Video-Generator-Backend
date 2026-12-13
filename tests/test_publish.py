import json

from app.services import explainer


def test_publish_defaults_use_first_title_and_hashtags(tmp_path, monkeypatch):
    monkeypatch.setattr(explainer, "project_dir", lambda project_id: tmp_path)
    (tmp_path / "metadata.json").write_text(json.dumps({"titles": ["A", "B"], "description": "text", "hashtags": ["#x", "#y"], "tags": ["one", "two"]}), encoding="utf-8")
    choice = explainer.read_publish("p")
    assert choice["title"] == "A" and choice["thumbnail"] == 1 and choice["description"].endswith("#x #y") and choice["tags"] == ["one", "two"]


def test_user_edits_win_and_tags_are_cleaned(tmp_path, monkeypatch):
    monkeypatch.setattr(explainer, "project_dir", lambda project_id: tmp_path)
    (tmp_path / "metadata.json").write_text(json.dumps({"titles": ["A"], "description": "d", "tags": ["old"]}), encoding="utf-8")
    explainer.save_publish("p", title="Mine", tags=["#new", " ", "tag two"], thumbnail=3)
    choice = explainer.read_publish("p")
    assert choice["title"] == "Mine" and choice["thumbnail"] == 3 and choice["tags"] == ["new", "tag two"] and choice["description"].startswith("d")


def test_coverr_credit_is_added_once_after_description_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(explainer, "project_dir", lambda _: tmp_path)
    explainer.save_publish("p", description="My narration summary")
    stock = tmp_path / "stock"
    stock.mkdir(exist_ok=True)
    (stock / "beat_001.json").write_text(json.dumps({
        "kind": "video", "source": "coverr", "title": "Lake", "page": "https://coverr.co/videos/lake",
    }), encoding="utf-8")
    description = explainer.read_publish("p")["description"]
    assert description.startswith("My narration summary")
    assert "https://coverr.co/videos/lake" in description
    assert "Pixabay" not in description
    assert explainer.save_publish("p", description=description)["description"] == description


def test_tags_follow_the_research_first_without_duplicates():
    from app.services.explainer_package import dynamic_tags
    tags = dynamic_tags(["Kiss science", "why do we kiss"], {"suggestions": ["Why do we kiss", "kiss meaning"], "common_tags": ["kiss", "science"]})
    assert tags[:2] == ["why do we kiss", "kiss meaning"] and tags.count("why do we kiss") == 1 and "Kiss science" in tags and "kiss" in tags


def test_roman_check_rejects_devanagari_titles_and_description():
    from app.services.explainer_package import LongMetadata, roman_enough
    good = LongMetadata(titles=["Insaan ne Kiss kyun shuru kiya?"], description="Kya aapne kabhi socha hai?")
    assert roman_enough(good)
    assert not roman_enough(LongMetadata(titles=["इंसान ने Kiss क्यों शुरू किया"], description="ok"))
    assert not roman_enough(LongMetadata(titles=["Kiss kyun?"], description="क्या आपने कभी सोचा है कि इंसान"))


def test_hindi_topup_is_skipped_when_enough_hindi_tags():
    from app.services.explainer_package import hindi_tag_topup
    tags = ["किस क्यों", "किस का सच", "इंसान", "साइंस", "दिमाग", "प्यार", "x"]
    assert hindi_tag_topup(tags, {}, None) == tags
