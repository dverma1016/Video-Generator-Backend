import pytest
from pydantic import ValidationError

from app.schemas import ProjectCreate
from app.services.formats import DEFAULT_FORMAT, FORMATS, MUSIC_MOODS, VISUAL_STYLES, catalog, get_format, style_key, style_prompt
from app.services.music import ACCENTS, MOODS
from app.services.story_agent import build_polish_prompt, build_system_prompt

# the prebuilt Gemini voices documented by Google; a typo here would fail at recording time
GEMINI_VOICES = {
    "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel",
    "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima",
    "Achird", "Zubenelgenubi", "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
}


def test_every_story_type_is_complete_and_uses_known_options():
    assert DEFAULT_FORMAT in FORMATS
    for fmt in FORMATS.values():
        assert fmt.story_block.startswith("THE STORY"), fmt.key
        assert fmt.visual in VISUAL_STYLES, fmt.key
        assert fmt.music in MUSIC_MOODS and fmt.music in MOODS, fmt.key
        assert fmt.voice in GEMINI_VOICES, fmt.key
        assert fmt.accent in ACCENTS, fmt.key
        assert 0.9 <= fmt.pace <= 1.3, fmt.key
        assert fmt.label and fmt.description and fmt.topic_hint and fmt.polish_focus and fmt.delivery_hint, fmt.key


def test_the_original_suspense_voice_is_kept():
    assert FORMATS["suspense_twist"].voice == "Algenib"


def test_story_types_sound_different_from_each_other():
    assert FORMATS["horror"].pace < FORMATS["suspense_twist"].pace < FORMATS["comedy"].pace
    assert FORMATS["comedy"].accent == "rimshot" and FORMATS["horror"].accent == "sting"
    assert FORMATS["comedy"].music != FORMATS["horror"].music


def test_prompts_are_filled_in_and_differ_by_story_type():
    prompts = {key: build_system_prompt(fmt) for key, fmt in FORMATS.items()}
    for key, fmt in FORMATS.items():
        assert "{story_block}" not in prompts[key] and "{delivery_hint}" not in prompts[key]
        assert fmt.story_block in prompts[key]
        assert fmt.delivery_hint in prompts[key]
        polish = build_polish_prompt(fmt)
        assert fmt.polish_focus in polish and "{polish_focus}" not in polish
    assert len(set(prompts.values())) == len(FORMATS)


def test_older_projects_with_a_plain_genre_word_still_resolve():
    assert get_format("Horror").key == "horror"
    assert get_format("Moral Story").key == "moral_fable"
    assert get_format("Auto Select").key == DEFAULT_FORMAT
    assert get_format(None).key == DEFAULT_FORMAT
    assert get_format("something else").key == DEFAULT_FORMAT


def test_style_falls_back_to_the_story_types_look():
    horror = FORMATS["horror"]
    assert style_key("auto", horror) == horror.visual
    assert style_key("Expressive 2D cartoon", horror) == horror.visual
    assert style_key("comic", horror) == "comic"
    assert "No text" in style_prompt("comic")


def test_catalog_lists_everything_the_form_needs_and_no_narrator_choice():
    data = catalog()
    assert {item["key"] for item in data["formats"]} == set(FORMATS)
    assert {item["key"] for item in data["styles"]} == set(VISUAL_STYLES)
    assert data["default_format"] == DEFAULT_FORMAT
    assert "voices" not in data
    assert all({"voice", "music", "accent"} <= set(item) for item in data["formats"])


def test_project_create_validates_the_choices_and_has_no_voice_field():
    ok = ProjectCreate(genre="comedy", visual_style="cartoon_comedy")
    assert (ok.genre, ok.visual_style) == ("comedy", "cartoon_comedy")
    default = ProjectCreate()
    assert (default.genre, default.visual_style) == (DEFAULT_FORMAT, "auto")
    assert "tts_voice" not in ProjectCreate.model_fields
    for bad in ({"genre": "nope"}, {"visual_style": "nope"}):
        with pytest.raises(ValidationError):
            ProjectCreate.model_validate(bad)


def test_formats_endpoint_serves_the_catalog():
    from fastapi.testclient import TestClient

    from app.main import app

    response = TestClient(app).get("/api/formats")
    assert response.status_code == 200
    assert {item["key"] for item in response.json()["formats"]} == set(FORMATS)


def test_a_long_topic_is_treated_as_a_script_to_follow_and_a_short_one_as_an_idea():
    from app.services.story_agent import FAITHFUL, SCRIPT_MODE_CHARS, creator_brief, is_script

    fmt = FORMATS["emotional"]
    script = "Ramesh rickshaw chalata tha. " * 30
    assert len(script) >= SCRIPT_MODE_CHARS and is_script(script)
    brief = creator_brief(script, fmt)
    assert "CREATOR SCRIPT" in brief and script in brief and "Do NOT invent a different story" in brief
    idea = creator_brief("ek rickshawwala", fmt)
    assert "CREATOR SCRIPT" not in idea and "ek rickshawwala" in idea
    assert fmt.topic_hint in creator_brief(None, fmt)
    assert "source of truth" in FAITHFUL
    assert ProjectCreate(topic=script * 3).topic is not None  # whole scripts fit in the topic box


def test_the_writer_is_given_a_word_budget_that_fits_the_length():
    from app.services.story_agent import word_budget

    target, ceiling = word_budget(70)
    assert 155 <= target <= 170 and target < ceiling <= 190  # about 2.3 spoken English words per second
    assert word_budget(90)[1] < 250
