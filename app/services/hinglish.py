"""Deterministic Devanagari -> Hinglish (Roman Hindi) transliteration used for on-screen captions."""
import re

_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ऋ": "ri",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o",
}
_MATRAS = {
    "ा": "A", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "ai",
    "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e",
}
_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ळ": "l",
}
_NUKTA = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "r", "ढ": "rh", "फ": "f"}
_HALANT, _NUKTA_MARK = "्", "़"
_NASALS = {"ं": "n", "ँ": "n", "ः": "h"}
_DIGITS = {ord("०") + i: str(i) for i in range(10)}

_COMMON = {
    "है": "hai", "हैं": "hain", "में": "mein", "मैं": "main", "नहीं": "nahi", "यह": "ye", "वह": "wo", "ये": "ye",
    "वे": "wo", "और": "aur", "क्या": "kya", "कुछ": "kuch", "लेकिन": "lekin", "एक": "ek", "तो": "to", "भी": "bhi",
    "हम": "hum", "आप": "aap", "तुम": "tum", "कि": "ki", "था": "tha", "थे": "the", "थी": "thi", "हूँ": "hoon",
    "हो": "ho", "को": "ko", "से": "se", "का": "ka", "की": "ki", "के": "ke", "ने": "ne", "पर": "par", "जब": "jab",
    "तब": "tab", "अब": "ab", "बहुत": "bahut", "सब": "sab", "कभी": "kabhi", "क्यों": "kyun", "कैसे": "kaise",
    "गया": "gaya", "गयी": "gayi", "गई": "gayi", "किया": "kiya", "दिया": "diya", "लिया": "liya", "कहा": "kaha",
    "रहा": "raha", "रही": "rahi", "रहे": "rahe", "वाला": "wala", "वाले": "wale", "साथ": "saath", "बाद": "baad",
    "सच": "sach", "जो": "jo", "ही": "hi", "उसने": "usne", "उसे": "use", "उन्हें": "unhein", "मुझे": "mujhe",
    "हमें": "humein", "तुम्हें": "tumhein", "जाल": "jaal",
    "अजीब": "ajeeb", "चाहिए": "chahiye", "थोड़ा": "thoda", "खड़ा": "khada", "टीम": "team", "तीन": "teen", "खून": "khoon", "सिर्फ": "sirf",
    "हफ्ते": "hafte", "पूरी": "poori", "छोड़": "chhod", "चमड़ी": "chamdi", "चढ़": "chadh", "जबड़ा": "jabda", "कड़वा": "kadva", "फितरत": "fitrat",
    "रफ्तार": "raftaar", "रूप": "roop", "रूह": "rooh", "नई": "nayi", "गए": "gaye", "जीभ": "jeebh", "फटने": "fatne", "बनाइए": "banaiye",
    "डालिए": "daaliye", "बघारते": "bagharte", "खुरदरी": "khurdari", "कलाई": "kalai", "चरमराया": "charmaraya", "फुसफुसाया": "phusphusaya",
    "पचास": "pachaas", "सुल्तान": "sultan", "सागवान": "sagwan", "वो": "wo", "इंतज़ार": "intezaar", "हाज़मा": "hazma",
    "नज़रों": "nazron", "मंज़र": "manzar", "ज़रूर": "zaroor", "दरवाज़ा": "darwaza", "रोज़": "roz", "नब्ज़": "nabz", "शहजादे": "shehzaade", "बचाइए": "bachaiye", "जाइए": "jaiye", "कीजिए": "kijiye", "बताइए": "bataiye", "आइए": "aaiye", "सावधान": "saavdhan", "करोड़पति": "crorepati", "लाख": "lakh", "प्यार": "pyaar", "ज़िंदगी": "zindagi", "एयर": "air", "कंडीशंड": "conditioned", "हॉल": "hall", "फार्महाउस": "farmhouse", "नन्हें": "nanhe",
    "नन्हा": "nanha", "डॉक्टर": "doctor", "एक्सपर्ट": "expert", "विशेषज्ञ": "visheshagya", "पिंजरे": "pinjre", "पिंजरा": "pinjra",
    "साहब": "saahab", "ट्रैंक्विलाइज़र": "tranquilizer", "गन": "gun", "बेडरूम": "bedroom", "सोफे": "sofe", "सोफा": "sofa",
    "फोन": "phone", "मोबाइल": "mobile", "ज़ू": "zoo", "ज़ूम": "zoom", "पुलिस": "police", "सर": "sir", "ज़िन्दगी": "zindagi", "ज़रूर": "zaroor",
}


def _syllables(word: str) -> list[list]:
    """Split a word into units of [roman_consonant_or_vowel, kind, vowel_roman]."""
    units: list[list] = []
    chars = list(word)
    i = 0
    while i < len(chars):
        ch = chars[i]
        if ch in _CONSONANTS:
            base = _CONSONANTS[ch]
            i += 1
            if i < len(chars) and chars[i] == _NUKTA_MARK:
                base = _NUKTA.get(ch, base)
                i += 1
            unit = [base, "C", "a"]  # inherent schwa until proven otherwise
            if i < len(chars) and chars[i] == _HALANT:
                unit[2] = ""
                i += 1
            elif i < len(chars) and chars[i] in _MATRAS:
                unit[2] = _MATRAS[chars[i]]
                unit.append("explicit")
                i += 1
            units.append(unit)
        elif ch in _VOWELS:
            roman = "a" if ch == "आ" and units else _VOWELS[ch]
            units.append([roman, "V", ""])
            i += 1
        elif ch in _NASALS:
            if units:
                units[-1][2] = units[-1][2] + _NASALS[ch] if units[-1][1] == "C" else units[-1][2]
                if units[-1][1] == "V":
                    units[-1][0] += _NASALS[ch]
            i += 1
        else:
            units.append([ch.translate(_DIGITS), "X", ""])
            i += 1
    return units


def _word(word: str) -> str:
    if word in _COMMON:
        return _COMMON[word]
    units = _syllables(word.replace("ज्ञ", "ग्य"))
    consonants = [index for index, unit in enumerate(units) if unit[1] == "C"]
    # Hindi schwa deletion: drop the inherent 'a' at word end and in V C(a) C V medial patterns.
    for index in reversed(consonants):
        unit = units[index]
        if unit[2] != "a" or len(unit) > 3:
            continue
        if index == len(units) - 1:
            unit[2] = ""
            continue
        previous_has_vowel = index > 0 and (units[index - 1][1] == "V" or units[index - 1][2] != "")
        following = units[index + 1] if index + 1 < len(units) else None
        if previous_has_vowel and following and following[1] == "C" and following[2] != "":
            unit[2] = ""
    parts = []
    for position, unit in enumerate(units):
        if unit[1] != "C":
            parts.append(unit[0])
            continue
        vowel = unit[2]
        if vowel.startswith("A"):  # long a: "raat", "baat", "khaana", but word-final "tha", "kya"
            vowel = ("a" if position == len(units) - 1 else "aa") + vowel[1:]
        parts.append(unit[0] + vowel)
    return "".join(parts)


def to_hinglish(text: str) -> str:
    """Transliterate Devanagari words; leave everything else (Latin, digits, punctuation) untouched."""
    def convert(match: re.Match) -> str:
        return _word(match.group(0))

    return re.sub(r"[ऀ-ॿ]+", convert, text.replace("।", ".").replace("॥", "."))


def caption_word(word: str) -> str:
    """Roman caption for a single spoken word, with sentence punctuation stripped."""
    cleaned = word.strip().strip("\"'“”‘’()[]{}-–—,.;:!?।॥")
    return cleaned if not re.search(r"[\u0900-\u097F]", cleaned) else to_hinglish(cleaned)
