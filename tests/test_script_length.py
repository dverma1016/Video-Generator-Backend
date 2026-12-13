import pytest

from app import config
from app.services import script_import


def long_script(lines: int, extra: str = "") -> str:
    body = "\n".join(f"यह कहानी की लाइन नंबर {i} है और इसमें कुछ बात है।{extra if i == 3 else ''}" for i in range(lines))
    return f"TITLE: x\n## शुरू | mood=calm\n{body}"


def test_a_short_long_script_is_refused_with_the_missing_length(monkeypatch):
    monkeypatch.setattr(config.get_config(), "explainer_import_min_minutes", 5.5)
    with pytest.raises(script_import.ScriptFormatError, match="too short for a long video"):
        script_import.parse(long_script(28))


def test_a_long_enough_script_is_accepted(monkeypatch):
    monkeypatch.setattr(config.get_config(), "explainer_import_min_minutes", 5.5)
    assert script_import.parse(long_script(55))["sections"]


def test_writer_notes_for_pause_and_real_footage():
    parsed = script_import.parse(long_script(12, " || pause: 2.5 || stock: ancient ruins"))
    beat = parsed["sections"][0]["beats"][3]
    assert beat["pause"] == 2.5 and beat["media"] == "stock" and beat["stock_query"] == "ancient ruins"
    beat = script_import.parse(long_script(12, " || diagram: human heart"))["sections"][0]["beats"][3]
    assert beat["media"] == "diagram"
