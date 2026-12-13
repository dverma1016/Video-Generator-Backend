from app.services import explainer_package, packaging_check as pc, picture_check, script_review

SCRIPT = {"title": "Ek Jheel Ne Ek Hi Raat Mein 1,700 Logon Ki Jaan Kaise Le Li?", "hook": "Nyos lake in Cameroon released a cloud of carbon dioxide",
          "sections": [{"beats": [{"show_label": "1,700 logon"}, {"show_label": "Nyos jheel CO2 gas"}]}]}


def test_vague_thumbnail_words_fail_and_concrete_ones_pass():
    assert pc.thumbnail_problems("JHEEL SE KYA NIKLA?", SCRIPT)  # one subject word, no number
    assert any("starts with" in item for item in pc.thumbnail_problems("YE ZINDA KAISE HAI?", SCRIPT))
    assert not pc.thumbnail_problems("1,700 LOGON ek jheel ki gas se", SCRIPT)  # a number
    assert not pc.thumbnail_problems("Nyos jheel ki CO2 gas", SCRIPT)  # two words of the video's own subject
    assert pc.thumbnail_problems("ONE", SCRIPT) and pc.thumbnail_problems("a b c d e f g h i j", SCRIPT)


def test_titles():
    assert pc.title_problems("Ek Jheel Ne Ek Hi Raat Mein 1,700 Logon Ki Jaan Kaise Le Li?", SCRIPT) == []
    assert any("characters" in item for item in pc.title_problems("x" * 80 + " 1700", SCRIPT))
    assert any("starts with" in item for item in pc.title_problems("Ye kya hai", SCRIPT))


def test_audit_feedback_and_notes_name_what_failed():
    found = pc.audit(["Ye kya hai"], ["JHEEL SE KYA NIKLA?", "1,700 LOGON ki jaan"], SCRIPT)
    assert set(found["titles"]) == {0} and set(found["thumbnails"]) == {0}
    assert "title 1" in pc.feedback(["Ye kya hai"], ["JHEEL SE KYA NIKLA?", "1,700 LOGON ki jaan"], found)
    assert pc.notes(found, ["Ye kya hai"], ["JHEEL SE KYA NIKLA?", "1,700 LOGON ki jaan"])[0].startswith("Title 1")


def test_the_gate_writes_failing_texts_again_once_and_lists_what_still_fails(monkeypatch):
    meta = explainer_package.LongMetadata(titles=["Ye kya hai", "Nyos jheel ne 1,700 logon ki jaan li"], description="d",
                                          thumbnails=[explainer_package.ThumbConcept(text="JHEEL SE KYA NIKLA?", scene="a lake")])
    better = explainer_package.LongMetadata(titles=["Ek raat mein 1,700 logon ki maut"], description="d",
                                            thumbnails=[explainer_package.ThumbConcept(text="1,700 LOGON ek raat mein", big="1,700 LOGON", small="ek raat mein", scene="s")])
    monkeypatch.setattr(explainer_package, "ask_json", lambda *args, **kwargs: better.model_dump_json())
    result = explainer_package.packaging_gate(meta, SCRIPT, "system", "request", None)
    assert result.titles[0] == "Ek raat mein 1,700 logon ki maut" and result.thumbnails[0].text == "1,700 LOGON ek raat mein" and result.packaging_notes == []
    monkeypatch.setattr(explainer_package, "ask_json", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("down")))
    weak = explainer_package.LongMetadata(titles=["Ye kya hai"], description="d", thumbnails=[explainer_package.ThumbConcept(text="YE KYA HAI", scene="s")])
    result = explainer_package.packaging_gate(weak, SCRIPT, "system", "request", None)
    assert len(result.packaging_notes) == 2 and "PACKAGING CHECK" in explainer_package.render_text(result)  # nothing is dropped, the owner is told


def test_opening_must_start_with_the_payoff():
    greeting = [{"number": 1, "text": "नमस्ते दोस्तों आज हम बात करेंगे", "impact": False}, {"number": 2, "text": "यह लंबी कहानी है", "impact": False}]
    flags = script_review.opening_flags(greeting)
    assert 1 in flags and len(flags[1]) == 2  # a greeting, and no hook in the first 30 seconds
    strong = [{"number": 1, "text": "127 घंटे तक उसका हाथ पत्थर के नीचे फंसा रहा", "impact": True}]
    assert script_review.opening_flags(strong) == {}
    late = [{"number": n, "text": "शब्द " * 30, "impact": False} for n in range(1, 4)] + [{"number": 4, "text": "तब सब बदल गया", "impact": True}]
    assert 1 in script_review.opening_flags(late)  # the hook came after about 90 words


def test_layered_scenes_get_their_own_strict_check_rule():
    assert "LAYERED SCENE" in picture_check.STRICT_PROMPT and "pasted figure" in picture_check.STRICT_PROMPT
    assert picture_check.is_clear("pasted figure: blue rectangle behind child")


def test_a_number_with_its_unit_is_two_words():
    assert pc.thumbnail_problems("67,800 साल!", {"title": "x"}) == []
