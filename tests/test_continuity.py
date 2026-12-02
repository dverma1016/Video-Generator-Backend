"""Story continuity: a lasting state stays in every picture until the story ends it, faces follow the moment, and the checker looks for both."""
import json

import numpy as np
from PIL import Image

from app.services import cast as casting
from app.services import continuity, explainer, picture_check

SCRIPT = {
    "cast": {"people": [{"id": "ravi", "name": "Ravi", "spoken_name": "रवि", "gender": "male", "age": "adult", "look": "thin face, black hair, blue kurta", "beats": [1, 2, 3, 4, 5]}], "lines": {}},
    "continuity": {
        "lasting": [{"who": "Ravi", "what": "his legs are pinned under a huge grey boulder", "start": 2, "end": 4},
                    {"who": "", "what": "heavy monsoon rain is falling", "start": 1, "end": 0}],
        "moments": {"3": {"feeling": "desperate pain", "people": [{"who": "Ravi", "face": "eyes squeezed shut, teeth gritted, tears", "body": "lying on his back, pushing at the boulder"}]},
                    "5": {"feeling": "pure joy", "people": [{"who": "Ravi", "face": "a wide happy smile", "body": "standing, arms raised"}]}},
    },
}


def test_a_lasting_state_stays_until_the_story_ends_it():
    assert [item["what"] for item in continuity.lasting_at(SCRIPT, 1)] == ["heavy monsoon rain is falling"]
    for number in (2, 3, 4):  # pinned from beat 2 to beat 4: never gone in between
        assert any("boulder" in item["what"] for item in continuity.lasting_at(SCRIPT, number, ["Ravi"]))
    assert not any("boulder" in item["what"] for item in continuity.lasting_at(SCRIPT, 5, ["Ravi"]))
    assert not any("boulder" in item["what"] for item in continuity.lasting_at(SCRIPT, 3, []))  # his state only when he is in the picture
    assert any("rain" in item["what"] for item in continuity.lasting_at(SCRIPT, 99, []))  # end 0 = to the end of the video


def test_the_prompt_carries_the_state_and_forbids_a_smile_in_a_sad_moment():
    sad = continuity.prompt_part(SCRIPT, 3, ["Ravi"])
    assert "boulder" in sad and "MUST still be clearly visible" in sad and "teeth gritted" in sad and "Nobody in this picture smiles" in sad
    happy = continuity.prompt_part(SCRIPT, 5, ["Ravi"])
    assert "wide happy smile" in happy and "Nobody in this picture smiles" not in happy and "boulder" not in happy
    assert continuity.prompt_part({}, 3, ["Ravi"]) == ""  # an old project without continuity: nothing changes
    prompt = explainer.build_image_prompt({"image_prompt": "a hillside", "bink": "none"}, "India", "look", story=sad)
    assert "boulder" in prompt


def test_the_checker_is_told_the_feeling_and_the_lasting_state():
    extra = continuity.check_part(SCRIPT, 3, ["Ravi"])
    assert "MUST STILL BE TRUE" in extra and "boulder" in extra and "REQUIRED FEELING: desperate pain" in extra and "Nobody may smile" in extra
    assert "Nobody may smile" not in continuity.check_part(SCRIPT, 5, ["Ravi"])
    assert "REQUIRED FEELING" in picture_check.STRICT_PROMPT and "MUST STILL BE TRUE" in picture_check.STRICT_PROMPT
    for problem in ("wrong feeling: Ravi is smiling", "continuity: the boulder is gone and Ravi stands"):
        assert picture_check.is_clear(problem), problem
    assert not picture_check.is_clear("Ravi looks a bit calm")


def test_model_answers_are_cleaned():
    names = {"ravi"}
    kept = continuity.clean_lasting([continuity.Lasting(who="Ravi", what="pinned under a rock", start=-3, end=500),
                                     continuity.Lasting(who="Stranger", what="holds a lamp", start=2, end=3),
                                     continuity.Lasting(who="", what="night", start=4, end=2),
                                     continuity.Lasting(who="", what="a hut on the beach", start=3, end=3),
                                     continuity.Lasting(who="", what="heavy rain", start=2, end=4)], names, [1, 2, 3, 4, 5])
    assert kept == [{"who": "Ravi", "what": "pinned under a rock", "start": 1, "end": 0}, {"who": "", "what": "heavy rain", "start": 2, "end": 4}]  # one-picture facts are dropped
    moments = continuity.clean_moments([continuity.Moment(beat=2, feeling="fear", people=[continuity.Shown(who="ravi", face="wide eyes", body="crouching"),
                                                                                            continuity.Shown(who="Nobody", face="x", body="y")]),
                                        continuity.Moment(beat=77, feeling="joy")], names, {1, 2, 3})
    assert list(moments) == ["2"] and [p["who"] for p in moments["2"]["people"]] == ["ravi"]


def test_build_asks_for_lasting_facts_then_moments(monkeypatch):
    answers = [json.dumps({"lasting": [{"who": "Ravi", "what": "pinned under a boulder", "start": 2, "end": 0}]}),
               json.dumps({"moments": [{"beat": 2, "feeling": "panic", "people": [{"who": "Ravi", "face": "screaming", "body": "lying pinned"}]}]})]
    asked = []

    def fake(providers, system, user, schema):
        asked.append(user)
        return answers.pop(0)

    monkeypatch.setattr("app.services.llm.ask_json", fake)
    beats = [{"number": 1, "text": "रवि पहाड़ पर गया।", "image_prompt": "a hill", "bink": "none"}, {"number": 2, "text": "पत्थर गिरा।", "image_prompt": "a rock falls on Ravi", "bink": "none"}]
    found = continuity.build(SCRIPT, beats, None)
    assert found["lasting"][0]["end"] == 0 and found["moments"]["2"]["people"][0]["face"] == "screaming"
    assert "pinned under a boulder" in asked[1]  # the moments are told the lasting facts
    assert "SHOWN: Ravi" in asked[1] and "these beats: [2]" in asked[1]  # and exactly which beats show whom (beat 1 shows nobody: a hill)


def test_only_one_front_view_of_a_character_is_sent_not_the_whole_sheet(tmp_path):
    sheet = np.full((768, 1344, 3), 220, dtype=np.uint8)
    sheet[60:440, 120:240] = (30, 60, 200)  # front view (full body, top left)
    sheet[60:440, 400:520] = (30, 60, 200)  # side view
    sheet[500:700, 120:300] = (200, 120, 90)  # a face close-up below
    person = {"id": "ravi"}
    (tmp_path / "characters").mkdir()
    Image.fromarray(sheet).save(casting.sheet_path(tmp_path, person))
    view = casting.reference_of(tmp_path, person)
    assert view == casting.front_path(tmp_path, person)
    with Image.open(view) as cut:
        assert cut.height > cut.width and cut.width < 250 and cut.height < 450  # one drawing, not the sheet
        pixels = np.asarray(cut.convert("RGB"))
    assert not ((pixels[..., 0] > 150) & (pixels[..., 2] < 120)).any()  # nothing of the face below came along
    assert "never copy the reference's standing pose, its calm or smiling face" in casting.prompt_part([{"name": "Ravi", "age": "adult", "gender": "male", "look": "x"}], True)
