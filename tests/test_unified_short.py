"""Shorts made on the long-video pipeline, and the voice that keeps a calm base with emotion only where a line needs it."""
import json

import pytest

from app import config as app_config
from app.services import cast as casting
from app.services import explainer, script_import
from app.services.explainer_story import Beat, OutlineSection, check_section, normalize_counts, short_beats_for, short_target_beats
from app.services.voice_agent import VoiceStudio

SHORT_SCRIPT = """TITLE: दो एटम बम, एक ज़िंदगी
HOOK_TITLE: मौत दो बार आई

SCRIPT:
! Narrator: एक इंसान ने दो एटम बम हमले झेले और फिर भी बच गया।
Narrator: नाम था त्सुतोमु यामागुची, उनतीस साल के जापानी शिप इंजीनियर।
Narrator: मई उन्नीस सौ पैंतालीस में कंपनी ने उन्हें काम पर हिरोशिमा भेजा।
यामागुची: बस एक दिन और, फिर मैं घर लौट जाऊँगा।
Narrator: सुबह सवा आठ बजे आसमान भयानक सफेद रोशनी से चमक उठा।
! Narrator: लिटिल बॉय एटम बम हिरोशिमा के ऊपर फट चुका था।
Narrator: वे ज़मीन पर गिरे और गर्मी ने उनका चेहरा झुलसा दिया।
Narrator: फिर भी वे नागासाकी की ट्रेन पकड़ कर घर पहुँचे।
"""


@pytest.fixture()
def workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path)
    return tmp_path


def test_a_short_script_is_read_into_hook_story_and_ending_sections():
    parsed = script_import.parse(SHORT_SCRIPT)
    assert parsed["short"] is True and parsed["hook_title"] == "मौत दो बार आई"
    assert [section["heading"] for section in parsed["sections"]] == ["Hook", "Story", "Ending"]
    beats = [beat for section in parsed["sections"] for beat in section["beats"]]
    assert len(beats) == 8 and beats[0]["impact"] and "Narrator" not in beats[0]["text"]
    assert beats[3]["text"].startswith("“") and beats[3]["speaker"] == "यामागुची"  # a character's line becomes a quote with its speaker
    assert 30 <= script_import.estimated_minutes(parsed) * 60 <= 40


def test_a_short_that_is_too_long_or_too_short_is_refused():
    with pytest.raises(script_import.ScriptFormatError):
        script_import.parse("TITLE: x\nSCRIPT:\nएक छोटी सी लाइन यहाँ लिखी है।\n")
    with pytest.raises(script_import.ScriptFormatError):
        script_import.parse("TITLE: x\nSCRIPT:\n" + "एक छोटी सी लाइन यहाँ लिखी है जो काफी लंबी है।\n" * 50)


def test_long_scripts_are_read_as_before():
    text = "TITLE: Test\n## One\n" + "यह एक छोटा सा परीक्षण वाक्य है जो हिंदी में लिखा गया है।\n" * 12
    parsed = script_import.parse(text)
    assert "short" not in parsed and len(parsed["sections"][0]["beats"]) == 12


def test_a_new_short_remembers_its_format_and_length(workdir, monkeypatch):
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    state = explainer.create_import(SHORT_SCRIPT)
    assert state["format"] == "short" and 30 <= state["seconds"] <= 40
    assert state["auto_approve"] is False and state["approved"] is False
    assert state["voice_emotion"] is True and state["sheet_model_big"] is True
    assert explainer.frame_size(state) == (768, 1344)
    long_state = explainer.create("Why do we dream?", 6)
    assert long_state["format"] == "long" and "seconds" not in long_state
    assert long_state["auto_approve"] is False and long_state["approved"] is False
    assert explainer.frame_size(long_state) == (1920, 1088)
    assert {project["format"] for project in explainer.list_projects()} == {"short", "long"}


def test_scheduled_drafts_keep_approval_enabled(workdir, monkeypatch):
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    monkeypatch.setattr(explainer, "topics", lambda: [{"title": "Night sky", "hook": "Why do stars twinkle?"}])
    scheduled = explainer.auto_run(force=True)
    assert scheduled["started"]
    state = explainer.read_state(scheduled["id"])
    assert state["auto_approve"] is False and state["approved"] is False


def test_an_old_project_keeps_the_way_it_was_made():
    assert explainer.frame_size({}) == (1920, 1088) and not explainer.is_short({})


def test_a_short_picture_prompt_is_vertical():
    beat = {"image_prompt": "a shipyard at dawn", "bink": "none"}
    vertical = explainer.build_image_prompt(beat, "Japan, 1945", "look", short=True)
    assert "9:16" in vertical and "16:9" not in vertical
    assert "16:9" in explainer.build_image_prompt(beat, "Japan, 1945", "look")


def test_emotion_only_where_the_line_needs_it():
    beats = [
        {"delivery": "calm, informative"}, {"delivery": "steady"}, {"delivery": "hushed, ominous"}, {"delivery": "steady"},
        {"delivery": "a worried whisper"}, {"delivery": "warm storytelling", "impact": True}, {"delivery": "deeply sad and heavy"},
    ]
    directions = explainer.emotion_directions(beats)
    assert directions[0] == directions[1] == explainer.EXPLAINER_DELIVERY  # plain lines keep the calm base
    assert "whisper" in directions[2] and directions[3] == directions[2] == directions[4]  # one calm line between two whispers joins them
    assert directions[5] == explainer.REVEAL
    assert "sad" in directions[6]


def test_an_emotional_take_keeps_the_speed_it_was_spoken_at(tmp_path, monkeypatch):
    studio = explainer.with_emotion(VoiceStudio(engine="gemini", ffmpeg="ffmpeg", ffprobe="ffprobe", gemini_key="k", gemini_model="m", openai_key="", voices={}, genders={}))
    assert studio.natural_pace and studio.profiles["narrator"] == explainer.BALANCED_NARRATOR
    commands = []
    monkeypatch.setattr(VoiceStudio, "_record", lambda self, block, directory: {"wav": tmp_path / "block_001.wav", "duration": 4.0, "words": []})
    (tmp_path / "block_001.wav").write_bytes(b"x")
    monkeypatch.setattr("app.services.voice_agent._run", lambda command, label: commands.append(command))
    from app.services.voice_agent import VoiceBlock
    block = VoiceBlock(1, "narrator", 0.0, deliveries=["a hushed, intimate near-whisper"], beats=[1], texts=["नमस्ते"])
    result = studio.synthesize(block, tmp_path)
    assert "atempo=1.000" in " ".join(commands[0]) and result["duration"] == 4.0


def test_short_beats_and_sections():
    assert short_target_beats(60) == 14
    counts = normalize_counts([OutlineSection(heading=str(i), summary="", beats=n) for i, n in enumerate([2, 8, 3, 2])], 14, least=2)
    assert abs(sum(counts) - 14) <= 1 and min(counts) >= 2


def test_a_short_is_as_long_as_its_story_needs():
    sections = lambda *n: [OutlineSection(heading=str(i), summary="", beats=b) for i, b in enumerate(n)]
    assert short_beats_for(sections(2, 5, 2)) == 9  # a small story stays small
    assert short_beats_for(sections(2, 20, 4)) == 18  # never longer than about 75 seconds
    assert short_beats_for(sections(2, 2, 2)) == 8


def test_short_lines_must_be_devanagari_and_complete():
    line = lambda text: Beat(text=text, image_prompt="a street")
    assert check_section([line("सपने दिमाग की सफ़ाई हैं")], 1, "hi", short=True) == ""
    assert "Latin" in check_section([line("REM में दिमाग जागता है")], 1, "hi", short=True)
    assert "next part" in check_section([line("इसका जवाब अगला भाग में")], 1, "hi", short=True)


def test_a_named_speaker_wins_over_the_models_guess():
    cast = {"people": [{"id": "yamaguchi", "name": "Tsutomu Yamaguchi", "spoken_name": "त्सुतोमु यामागुची"}], "lines": {}}
    beats = [{"number": 4, "speaker_hint": "यामागुची", "text": "“बस एक दिन और”"}, {"number": 5, "text": "x"}]
    assert casting.apply_speaker_hints(cast, beats)["lines"] == {"4": "yamaguchi"}


def test_a_short_has_no_stock_clips_or_fact_pauses():
    from app.services.explainer_story import finish_sections
    sections = [{"heading": "h", "beats": [{"text": "x", "media": "stock", "stock_query": "sky", "show_label": "4 facts", "bink": "none", "impact": False, "pause_before": 0.0} for _ in range(6)]}]
    finish_sections(sections, short=True)
    assert all(beat["media"] == "image" and not beat["show_label"] for beat in sections[0]["beats"])
    assert json.dumps(sections)  # still plain data


@pytest.mark.parametrize("variant", [
    SHORT_SCRIPT.replace("SCRIPT:\n", ""),  # no SCRIPT: line at all
    SHORT_SCRIPT.replace("SCRIPT:", "**Script:**"),
    SHORT_SCRIPT.replace("SCRIPT:\n", "SCRIPT: "),  # the first line on the same row
    SHORT_SCRIPT.replace("SCRIPT:", "## SCRIPT"),
])
def test_a_short_script_is_recognised_in_every_usual_spelling(variant):
    assert script_import.is_short_format(variant)
    parsed = script_import.parse(variant)
    beats = [beat for section in parsed["sections"] for beat in section["beats"]]
    assert parsed["short"] and parsed["hook_title"] == "मौत दो बार आई" and len(beats) == 8
    assert beats[0]["text"].startswith("एक इंसान")


def test_a_long_script_is_not_taken_for_a_short():
    text = "TITLE: Test\nMOOD: calm\n## Scripts of the past | mood=dark\n" + "यह एक छोटा सा परीक्षण वाक्य है जो हिंदी में लिखा गया है।\n" * 12
    assert not script_import.is_short_format(text)


def test_invisible_characters_from_copy_paste_do_not_break_a_script():
    pasted = "\ufeff" + SHORT_SCRIPT.replace("SCRIPT:", "SCRIPT:\u00a0").replace("TITLE:", "TITLE:\u200b", 1)
    parsed = script_import.parse(pasted)
    assert parsed["short"] and parsed["title"] == "दो एटम बम, एक ज़िंदगी"


def test_plain_narrator_lines_are_accepted_on_the_short_page():
    pasted = "\n".join(
        f"Narrator: यह कहानी की पंक्ति नंबर {number} है और पूरी तरह हिंदी में लिखी गई है।"
        for number in range(1, 13)
    )
    parsed = script_import.parse(pasted, format_hint="short")
    beats = [beat for section in parsed["sections"] for beat in section["beats"]]
    assert parsed["short"] is True
    assert len(beats) == 12
    assert all(not beat["text"].startswith("Narrator:") for beat in beats)
    assert parsed["title"].startswith("यह कहानी")


def test_plain_narrator_lines_are_sectioned_on_the_long_page():
    pasted = "\n".join(
        f"Narrator: यह लंबे वीडियो की पंक्ति नंबर {number} है और पूरी तरह हिंदी में लिखी गई है।"
        for number in range(1, 13)
    )
    parsed = script_import.parse(pasted, format_hint="long")
    beats = [beat for section in parsed["sections"] for beat in section["beats"]]
    assert "short" not in parsed
    assert [len(section["beats"]) for section in parsed["sections"]] == [8, 4]
    assert len(beats) == 12
    assert all(not beat["text"].startswith("Narrator:") for beat in beats)


ONE_FORMAT = """TITLE: दो एटम बम, एक ज़िंदगी
FORMAT: short
HOOK_TITLE: मौत दो बार आई
MOOD: dark
SETTING: Japan in August 1945: Hiroshima and Nagasaki, shipyards, trains and burnt streets
CHARACTERS:
- यामागुची = Tsutomu Yamaguchi | male | adult | a 29-year-old Japanese ship engineer, short black hair, thin face, grey 1940s work shirt

## Hook | mood=dark
! एक इंसान ने दो एटम बम हमले झेले, और फिर भी बच गया। || picture: a lone engineer standing in a burnt street, two mushroom clouds far behind || voice: stunned, low
नाम था त्सुतोमु यामागुची, उनतीस साल के जापानी शिप इंजीनियर।
## Story | mood=dark
यामागुची: बस एक दिन और, फिर मैं घर लौट जाऊँगा। || voice: tired but hopeful
सुबह सवा आठ बजे आसमान भयानक सफेद रोशनी से चमक उठा।
वे ज़मीन पर गिरे और गर्मी ने उनका चेहरा झुलसा दिया।
फिर भी वे नागासाकी की ट्रेन पकड़ कर घर पहुँचे।
"""


def test_long_and_short_use_one_format_with_characters_and_line_directions():
    parsed = script_import.parse(ONE_FORMAT)
    assert parsed["short"] and parsed["hook_title"] == "मौत दो बार आई" and parsed["mood"] == "dark"
    assert [s["heading"] for s in parsed["sections"]] == ["Hook", "Story"]
    first = parsed["sections"][0]["beats"][0]
    assert first["impact"] and first["text"].endswith("बच गया।") and first["picture"].startswith("a lone engineer") and first["voice"] == "stunned, low"
    assert parsed["sections"][1]["beats"][0]["speaker"] == "यामागुची"
    person = parsed["characters"][0]
    assert person["name"] == "Tsutomu Yamaguchi" and person["spoken_name"] == "यामागुची" and person["gender"] == "male" and "Japanese" in person["look"]
    as_long = script_import.parse(ONE_FORMAT.replace("FORMAT: short", "FORMAT: long") + "\n".join(["यह कहानी की एक और पंक्ति है जो हिंदी में लिखी गई है।"] * 4))
    assert "short" not in as_long and as_long["characters"] == parsed["characters"]


def test_format_line_wins_over_the_page():
    assert script_import.parse(ONE_FORMAT, format_hint="long")["short"]


def test_the_writers_characters_win_over_the_models_guess():
    beats = [{"number": 1, "text": "नाम था त्सुतोमु यामागुची"}, {"number": 2, "text": "“बस एक दिन और”", "speaker_hint": "यामागुची"}, {"number": 3, "text": "x"}]
    written = [{"name": "Tsutomu Yamaguchi", "spoken_name": "यामागुची", "gender": "male", "age": "adult", "look": "Japanese engineer, grey shirt"}]
    added = casting.apply_written_cast({"people": [], "lines": {}}, written, beats)
    assert added["people"][0]["beats"] == [1, 2] and added["people"][0]["look"] == "Japanese engineer, grey shirt"
    guessed = {"people": [{"id": "yamaguchi", "name": "Yamaguchi", "spoken_name": "यामागुची", "gender": "male", "age": "old", "look": "an Indian man", "beats": [3]}], "lines": {}}
    fixed = casting.apply_written_cast(guessed, written, beats)["people"][0]
    assert fixed["look"] == "Japanese engineer, grey shirt" and fixed["age"] == "adult" and fixed["beats"] == [1, 2, 3]



def test_the_character_sheet_shows_views_expressions_and_poses_and_scenes_take_only_the_look():
    person = {"id": "tsutomu_yamaguchi", "name": "Tsutomu Yamaguchi", "spoken_name": "यामागुची", "gender": "male", "age": "adult", "look": "Japanese engineer, grey shirt", "beats": [1, 2, 3]}
    sheet = casting.sheet_prompt(person)
    assert "turnaround" in sheet and "frightened" in sheet and "sitting on a bench" in sheet and casting.SHEET_SIZE == (1344, 768)
    part = casting.prompt_part([person], True)
    assert "ONLY for the face shape, hair, skin and clothes" in part and "exactly ONCE" in part
    prompt = explainer.build_image_prompt({"image_prompt": "a crowded train", "bink": "none"}, "Japan", "look", short=True)
    assert "no collage" in prompt and "no panels" in prompt


def test_the_hero_is_not_pasted_into_a_picture_that_does_not_show_him():
    person = {"id": "tsutomu_yamaguchi", "name": "Tsutomu Yamaguchi", "spoken_name": "यामागुची", "gender": "male", "age": "adult", "look": "x", "beats": [1, 2, 3, 4]}
    script = {"cast": {"people": [person], "lines": {"4": "tsutomu_yamaguchi"}}}
    shown = lambda number, prompt: casting.people_in_picture(script, {"number": number, "image_prompt": prompt})  # noqa: E731
    assert shown(1, "Yamaguchi sitting on a bench in a dark train") == [person]
    assert shown(2, "an exhausted man with a bandaged arm at a station") == [person]
    assert shown(3, "a mushroom cloud rises over the city at dusk") == []
    assert shown(4, "a mushroom cloud over the harbour") == [person]  # he speaks this line
    assert shown(9, "Yamaguchi on a bridge") == []  # not listed for this beat
