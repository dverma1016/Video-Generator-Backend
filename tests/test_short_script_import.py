import json

import pytest

from app.services import short_script_import
from app.services.short_script_import import ShortScriptFormatError


SCRIPT = """TITLE: Do Bomb, Ek Zindagi
HOOK_TITLE: Do Baar Maut Se Saamna
SUMMARY: Tsutomu Yamaguchi ki sachchi kahani
MORAL: Jung mein koi asli vijeta nahi hota.

SCRIPT:
! Narrator: Pehli line bilkul isi tarah rehni chahiye.
Narrator: Doosri line bhi badalni nahi chahiye.
Tsutomu: Yeh mera chhota sa dialogue hai.
Narrator: Aakhri line video ko poora karti hai.
"""


def test_short_script_parser_reads_metadata_speakers_and_impact():
    parsed = short_script_import.parse(SCRIPT, target_duration=45)
    assert parsed.title == "Do Bomb, Ek Zindagi"
    assert parsed.hook_title == "Do Baar Maut Se Saamna"
    assert [beat.speaker for beat in parsed.beats] == ["Narrator", "Narrator", "Tsutomu", "Narrator"]
    assert parsed.beats[0].impact and not parsed.beats[1].impact


@pytest.mark.parametrize(
    "text,match",
    [
        ("SCRIPT:\nNarrator: one\nNarrator: two\nNarrator: three\nNarrator: four", "title"),
        ("TITLE: x\nSCRIPT:\nNarrator: only one", "4 to 80"),
        ("TITLE: x\nNarrator: line before marker\nSCRIPT:\nNarrator: x\nNarrator: y\nNarrator: z\nNarrator: q", "before SCRIPT"),
    ],
)
def test_short_script_parser_explains_bad_input(text, match):
    with pytest.raises(ShortScriptFormatError, match=match):
        short_script_import.parse(text)


class FakeDirector:
    def _json(self, system, user, schema, **kwargs):
        source = json.loads(user)
        return json.dumps(
            {
                "title": "rewritten title",
                "hook_title": "rewritten hook",
                "summary": "rewritten summary",
                "moral": "rewritten moral",
                "characters": [
                    {
                        "character_id": "tsutomu",
                        "name": "Tsutomu",
                        "gender": "male",
                        "age_group": "adult",
                        "appearance_en": "A Japanese engineer in a neat 1940s work suit",
                    }
                ],
                "beats": [
                    {
                        "beat_number": line["n"],
                        "speaker": "tsutomu" if line["speaker_label"] == "Tsutomu" else "narrator",
                        "text": "the model tried to rewrite this",
                        "delivery": "serious documentary narration",
                        "visual_prompt": f"Cinematic historical scene {line['n']}",
                        "impact": False,
                    }
                    for line in source["locked_lines"]
                ],
            },
            ensure_ascii=False,
        )


def test_director_can_add_visuals_but_cannot_change_imported_words():
    story = short_script_import.build(FakeDirector(), SCRIPT, genre="facts", language="Hindi", target_duration=45)
    parsed = short_script_import.parse(SCRIPT)
    assert story.title == parsed.title and story.hook_title == parsed.hook_title
    assert [beat.text for beat in story.beats] == [beat.text for beat in parsed.beats]
    assert story.beats[0].impact and story.beats[0].pause_before >= 0.6
    assert story.beats[2].speaker == "tsutomu"
    assert all(beat.visual_prompt.startswith("Cinematic historical scene") for beat in story.beats)
    assert all(beat.new_image for beat in story.beats)
