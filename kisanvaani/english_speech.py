"""English words for what the English voice would misread or skip in an English answer.

tts.normalize already turns numbers, dates and units into English words. This covers the rest:

    "DAP", "EC", "MSP"   -> "dee ay pee", "ee see", "em ess pee"  (the voice otherwise says "dap")
    "ESC-7DBF12AB"       -> "ee ess see seven dee bee eff one two ay bee"
    "L0012"              -> "el zero zero one two"  (not "litres zero zero one two")
    "10:00 AM", "07:30"  -> "ten o'clock ay em", "seven thirty"
    "3rd", "16.5°C"      -> "third", "16.5 degrees Celsius"
    "छिड़काव के नियम"     -> "chhidakaav ke niyam"  (Hindi, Telugu or Tamil inside an English answer,
                            such as a guide's section title, in Latin letters; the English voice
                            cannot read those scripts and used to skip them)

Used only for speech (tts.synthesize, English answers); the text on screen is unchanged.
"""
from __future__ import annotations

import re
import unicodedata

LETTERS = {"a": "ay", "b": "bee", "c": "see", "d": "dee", "e": "ee", "f": "eff", "g": "jee", "h": "aitch",
           "i": "eye", "j": "jay", "k": "kay", "l": "el", "m": "em", "n": "en", "o": "oh", "p": "pee", "q": "cue",
           "r": "ar", "s": "ess", "t": "tee", "u": "you", "v": "vee", "w": "double you", "x": "ex", "y": "why",
           "z": "zed"}
DIGITS = "zero one two three four five six seven eight nine".split()
# All-capital words that are words, not letters to spell out
CAPS_WORDS = {"OK", "NOT", "DO", "NO", "AND", "OR", "IF", "IS", "IT", "ON", "IN", "AT", "TO", "BE", "ALL", "ANY",
              "STOP", "ONLY", "NOTE"}
_ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
            "nine": "ninth", "twelve": "twelfth"}


def _spell(token: str) -> str:
    return " ".join(DIGITS[int(c)] if c.isdigit() else LETTERS[c.lower()] for c in token if c.isalnum())


def _ordinal(m: re.Match) -> str:
    from kisanvaani.tts import number_words
    words = number_words(int(m.group(1))).split()
    last = words[-1]
    words[-1] = _ORDINAL.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return " ".join(words)


def _time(hour: int, minute: int, half: str | None) -> str:
    from kisanvaani.tts import _below_100, number_words
    if hour > 23 or minute > 59:
        return f" {number_words(hour)} {number_words(minute)} "
    words = number_words(hour) + (" o'clock" if not minute else
                                   f" oh {DIGITS[minute]}" if minute < 10 else f" {_below_100(minute)}")
    return f" {words}" + (f" {_spell(half)} " if half else " ")


# ---- Hindi, Telugu and Tamil words in Latin letters -------------------------------------------
# Telugu and Tamil letters sit at the same place in their Unicode blocks as Devanagari ones, so both
# are moved into Devanagari first and spelled from one table.
_V = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o",
      "औ": "au", "ऑ": "o", "ऎ": "e", "ऒ": "o"}
_SIGNS = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
          "ॉ": "o", "ॆ": "e", "ॊ": "o", "ॅ": "e"}
_C = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
      "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
      "ऩ": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ऱ": "r", "ल": "l",
      "ळ": "l", "ऴ": "zh", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h"}
_NUKTA = {"ज": "z", "फ": "f", "ड": "r", "ढ": "rh", "क": "q", "ख": "kh", "ग": "g"}


def _to_devanagari(ch: str) -> str:
    o = ord(ch)
    if 0x0C00 <= o <= 0x0C7F:  # Telugu
        return chr(o - 0x300)
    if 0x0B80 <= o <= 0x0BFF:  # Tamil
        return chr(o - 0x280)
    return ch


def romanize(word: str) -> str:
    """One word in Devanagari, Telugu or Tamil script -> Latin letters, by sound (approximate)."""
    hindi = any("ऀ" <= c <= "ॿ" for c in word)
    tamil = any("஀" <= c <= "௿" for c in word)
    chars = [_to_devanagari(c) for c in unicodedata.normalize("NFD", word)]
    out = []
    for i, ch in enumerate(chars):
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if ch in _C:
            sound = _NUKTA[ch] if nxt == "़" and ch in _NUKTA else _C[ch]
            j = i + 2 if nxt == "़" else i + 1
            after = chars[j] if j < len(chars) else ""
            out.append(sound)
            if after not in _SIGNS and after != "्" and not (hindi and j >= len(chars)):
                out.append("a")  # the letter's own vowel (Hindi drops it at the end of a word)
        elif ch in _V:
            out.append(_V[ch])
        elif ch in _SIGNS:
            out.append(_SIGNS[ch])
        elif ch in "ंँ":
            out.append("n")
        elif ch == "ः":
            out.append("h")
    latin = "".join(out)
    if tamil:  # Tamil writes one letter for k/g, t/d, p/b: after a nasal it is said voiced (வரங்கல் = varangal)
        for a, b in (("nk", "ng"), ("nch", "nj"), ("nt", "nd"), ("mp", "mb")):
            latin = latin.replace(a, b)
    return latin


_INDIC = r"[ऀ-ॿ஀-௿ఀ-౿]+"


def words(text: str) -> str:
    """Everything in an English answer that the English voice would misread or skip -> English words."""
    t = re.sub(r"https?://\S+", " ", text)  # links and citation tags are not read out (as in tts.normalize)
    t = re.sub(r"\[(?:[SDC]\d+|[^\]]{0,40}\d[^\]]{0,40})\]", " ", t)
    t = re.sub(r"\bp\.\s?a\.", "per year", t)
    t = re.sub(r"\b(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?",
               lambda m: f"{m.group(1)} " + _time(int(m.group(2)), int(m.group(3)), None), t)
    t = re.sub(r"(?<![\d:.])(\d{1,2}):(\d{2})(?![\d:])(?:\s*([AaPp])\.?\s?[Mm]\b\.?)?",
               lambda m: _time(int(m.group(1)), int(m.group(2)), (m.group(3) + "m").upper() if m.group(3) else None), t)
    t = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", _ordinal, t)
    t = re.sub(r"\b[A-Za-z]+(?:-?[A-Za-z]*\d[A-Za-z\d]*)+\b", lambda m: f" {_spell(m.group(0))} ", t)  # IDs
    t = re.sub(r"°\s*C\b", " degrees Celsius", t)
    t = re.sub(r"\b[A-Z]{2,5}s?\b", lambda m: m.group(0) if m.group(0) in CAPS_WORDS else
               f" {_spell(m.group(0).rstrip('s') if m.group(0)[-1] == 's' else m.group(0))}"
               + ("s " if m.group(0)[-1] == "s" else " "), t)  # acronyms: DAP, EC, MSP, KCCs
    t = re.sub(_INDIC, lambda m: romanize(m.group(0)), unicodedata.normalize("NFC", t))
    return re.sub(r"[ \t]+", " ", t)
