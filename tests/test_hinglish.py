from app.services.hinglish import caption_word, to_hinglish


def test_common_words_use_hinglish_spelling():
    assert to_hinglish("है नहीं में") == "hai nahi mein"


def test_schwa_is_dropped_like_spoken_hindi():
    assert to_hinglish("अजगर") == "ajgar"
    assert to_hinglish("शेख") == "shekh"
    assert to_hinglish("बहुत") == "bahut"


def test_caption_word_strips_punctuation():
    assert caption_word("रखा,") == "rakha"
    assert caption_word("।") == ""
