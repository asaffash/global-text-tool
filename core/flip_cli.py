"""Keyboard-layout flipping logic, kept independent from Windows integration."""
HE_TO_EN = {
    "/": "q", "׳": "w", "ק": "e", "ר": "r", "א": "t", "ט": "y",
    "ו": "u", "ן": "i", "ם": "o", "פ": "p", "]": "[", "[": "]",
    "ש": "a", "ד": "s", "ג": "d", "כ": "f", "ע": "g", "י": "h",
    "ח": "j", "ל": "k", "ך": "l", "ף": ";", ",": "'",
    ";": "`", "ז": "z", "ס": "x", "ב": "c", "ה": "v", "נ": "b",
    "מ": "n", "צ": "m", "ת": ",", "ץ": ".", ".": "/",
}

EN_TO_HE = {
    "q": "/", "w": "׳", "e": "ק", "r": "ר", "t": "א", "y": "ט",
    "u": "ו", "i": "ן", "o": "ם", "p": "פ", "[": "]", "]": "[",
    "a": "ש", "s": "ד", "d": "ג", "f": "כ", "g": "ע", "h": "י",
    "j": "ח", "k": "ל", "l": "ך", ";": "ף", "'": ",",
    "`": ";", "z": "ז", "x": "ס", "c": "ב", "v": "ה", "b": "נ",
    "n": "מ", "m": "צ", ",": "ת", ".": "ץ", "/": ".",
    "\\": "\\",
}


HEBREW_LETTERS = set("אבגדהוזחטיכךלמםנןסעפףצץקרשת")
ENGLISH_LETTERS = set("abcdefghijklmnopqrstuvwxyz")


def flip_text(text: str) -> str:
    hebrew_count = sum(ch in HEBREW_LETTERS for ch in text)
    english_count = sum(ch.lower() in ENGLISH_LETTERS for ch in text)

    if hebrew_count > english_count:
        return "".join(HE_TO_EN.get(ch, ch) for ch in text)

    if english_count > hebrew_count:
        return "".join(EN_TO_HE.get(ch.lower(), ch) for ch in text)

    return text
