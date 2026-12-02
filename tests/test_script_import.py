import json

import pytest

from app.services import explainer, script_import
from app.services.script_import import ScriptFormatError

SCRIPT = """TITLE: Why do we fall for some people?
TITLE_HINDI: हम कुछ लोगों पर फ़िदा क्यों हो जाते हैं?
MOOD: calm
HEALTH: no

## हुक | mood=light
क्या आपने कभी सोचा है कि एक अजनबी को देखते ही दिल क्यों तेज़ धड़कता है?
यह इत्तेफ़ाक नहीं है, इसके पीछे आपके ब्रेन का पूरा खेल है।
- आज हम इसी राज़ को खोलेंगे।
## पहला फ़्लैश | mood=dark
सबसे पहले आपकी आँखें किसी चेहरे को पकड़ती हैं।
! और सिर्फ़ एक सेकंड के दसवें हिस्से में ब्रेन अपनी राय बना लेता है।
उसके बाद ब्रेन का रिवॉर्ड सिस्टम चालू हो जाता है, और डोपामिन निकलता है।
## सुगंध
फिर बारी आती है सुगंध की, जिसे हम पहचानते भी नहीं।
कुछ रिसर्चर मानते हैं कि हमारी नाक इम्यून सिस्टम के बारे में हल्का सा इशारा पकड़ लेती है।
लेकिन यह बहस अभी पूरी तरह खत्म नहीं हुई है, इसलिए इसे पक्का नियम मत समझिए।
1. आख़िर में बात यह है कि आकर्षण कोई जादू नहीं, ब्रेन का हिसाब है।
2) अगली बार जब दिल धड़के, तो मुस्कुराकर सोचिए कि ब्रेन अपना काम कर रहा है।
"""


def test_the_pasted_text_is_read_into_sections_and_beats_without_changing_a_word():
    parsed = script_import.parse(SCRIPT)
    assert parsed["title"] == "Why do we fall for some people?" and parsed["title_hindi"].startswith("हम") and parsed["mood"] == "calm" and not parsed["health"]
    assert [s["heading"] for s in parsed["sections"]] == ["हुक", "पहला फ़्लैश", "सुगंध"] and [s["mood"] for s in parsed["sections"]] == ["light", "dark", ""]
    first = [b["text"] for b in parsed["sections"][0]["beats"]]
    assert first[2] == "आज हम इसी राज़ को खोलेंगे।"  # the bullet sign is dropped, nothing else
    assert [b["impact"] for b in parsed["sections"][1]["beats"]] == [False, True, False]
    assert parsed["sections"][2]["beats"][-1]["text"].startswith("अगली बार")  # "2)" numbering is dropped too
    assert parsed["warnings"] == []


def test_a_very_long_line_is_cut_at_its_sentence_ends_and_a_line_that_cannot_be_cut_is_refused():
    long = " ".join(["यह बहुत ज़रूरी बात है।"] * 8)  # 8 sentences of 4 words
    parts = script_import._split_long(long, 5)
    assert len(parts) > 1 and all(len(part.split()) <= 22 for part in parts) and " ".join(parts) == long
    with pytest.raises(ScriptFormatError, match="too long"):
        script_import._split_long(" ".join(["शब्द"] * 60), 7)


@pytest.mark.parametrize("text,match", [
    ("## हुक\n" + "\n".join(f"यह लाइन नंबर {n} है और यह हिंदी में है।" for n in range(12)), "TITLE"),
    ("TITLE: x\n## हुक\nछोटी सी बात है।", "only 1 lines"),
    ("TITLE: x\nयह लाइन किसी सेक्शन के बिना है।", "only 1 lines"),  # lines without a heading are fine; one line is too little
    ("TITLE: x\n## Hook\n" + "\n".join(f"This is line number {n} in plain English words." for n in range(12)), "Devanagari"),
])
def test_text_that_cannot_be_used_says_what_to_change(text, match):
    with pytest.raises(ScriptFormatError, match=match):
        script_import.parse(text)


class FakeAgent:
    """Answers like the model: one direction for every numbered line it is given."""

    def __init__(self):
        self.calls = 0

    def _json(self, system, user, schema, temperature=0.4, timeout=300, **kwargs):
        self.calls += 1
        if "Reply with one JSON object {\"setting\"" in system:
            return json.dumps({"setting": "a warm cartoon world of streets, cafes and the inside of the brain"})
        lines = [line for line in user.split("LINES:\n", 1)[1].split("\nFix this")[0].split("\n") if line.strip()]
        return json.dumps({"mood": "calm", "beats": [{"n": n, "delivery": "warm", "image_prompt": f"scene {n}", "bink": "points at it" if n == 1 else "none", "impact": n == 2,
                                                       "media": "diagram" if n == 3 else "image", "stock_query": "human brain" if n == 3 else "", "show_label": "brain reward" if n == 3 else ""}
                                                      for n in range(1, len(lines) + 1)]})


def test_the_studio_script_keeps_the_narration_exactly_and_adds_the_directions(monkeypatch):
    from app import config

    cfg = config.get_config()
    monkeypatch.setattr(cfg, "pixabay_api_key", "")
    monkeypatch.setattr(cfg, "explainer_reference_images", True)
    saved, agent = [], FakeAgent()
    script = script_import.build(agent, SCRIPT, "hi", "Bink", checkpoint={}, save=lambda parts: saved.append(json.dumps(parts)))
    parsed = script_import.parse(SCRIPT)
    assert [b["text"] for s in script["sections"] for b in s["beats"]] == [b["text"] for s in parsed["sections"] for b in s["beats"]]  # not one word changed
    assert script["title"] == parsed["title"] and script["hook"] == parsed["sections"][0]["beats"][0]["text"] and script["setting"].startswith("a warm cartoon world") and script["imported"]
    assert [s["mood"] for s in script["sections"]] == ["light", "dark", "calm"]  # the writer's mood wins, the model fills the gap
    first = script["sections"][0]["beats"]
    assert first[0]["pause_before"] == 0.6 and first[0]["image_prompt"] == "scene 1" and first[0]["impact"] is False  # the first line of a section is never the reveal
    assert [b["impact"] for b in script["sections"][1]["beats"]] == [False, True, False]  # the writer's "!" marks the one reveal of the section
    assert sum(b["impact"] for s in script["sections"] for b in s["beats"]) == 3 and [b["impact"] for b in script["sections"][0]["beats"]] == [False, True, False]  # at most one per section
    assert agent.calls == 4 and len(saved) == 4  # one call for the setting and one for each section, each saved as it is done
    again = FakeAgent()
    script_import.build(again, SCRIPT, "hi", "Bink", checkpoint=json.loads(saved[-1]), save=lambda parts: None)
    assert again.calls == 0  # a stopped run continues from the saved parts


def test_a_direction_that_is_in_hindi_or_incomplete_is_asked_for_again(monkeypatch):
    class Careless(FakeAgent):
        def _json(self, system, user, schema, **kwargs):
            answer = json.loads(super()._json(system, user, schema, **kwargs))
            if "Fix this" not in user and "LINES" in user and self.calls < 3:
                answer["beats"][0]["image_prompt"] = "दिल की तस्वीर"
            return json.dumps(answer)

    agent = Careless()
    script = script_import.build(agent, SCRIPT, "hi", "Bink", checkpoint={})
    assert all(not any("ऀ" <= ch <= "ॿ" for ch in beat["image_prompt"]) for s in script["sections"] for beat in s["beats"])


def test_an_imported_project_keeps_the_pasted_text_and_skips_the_writing(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config.get_config(), "explainer_output_dir", tmp_path)
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    state = explainer.create_import(SCRIPT)
    assert state["imported"] and state["title"].startswith("Why do we fall") and state["minutes"] >= 1
    assert (explainer.project_dir(state["id"]) / "script_source.txt").read_text(encoding="utf-8") == SCRIPT
    with pytest.raises(ScriptFormatError):
        explainer.create_import("TITLE: only a title")
