"""Written text made speakable before it is rendered (review #155, Q3; docs/SPEECH_API.md §7).

@canonical speech.spoken_text -- one versioned rule, ``SPOKEN_TEXT_RULE``, turns a segment's
written text into the words the model reads. The rule is English and generic. Its lexicon is
the fixed list of abbreviations and units below, which is public and holds nothing of Cole's;
a personal lexicon of names and terms is review item B4's.

- **Markdown**: emphasis, inline code, headings, list bullets and block quotes lose their marks;
  a link or image keeps its text.
- **Web addresses** read as their host ("example dot com"); an e-mail address as "name at
  host dot com".
- **Emoji** and other pictographs are dropped.
- **Abbreviations**: titles (Dr., Mr., Mrs., Ms., Prof., Jr., Sr.), Latin ones (e.g., i.e.,
  etc., vs.), "a.m." and "p.m.", "No." before a number.
- **Numbers**:
  - currency ($, €, £, with cents);
  - percentages;
  - times (3:05, 3:30 p.m.);
  - ISO dates (2026-12-08);
  - years (1999, 2026) and ordinals (21st);
  - decimals, grouped thousands, signs;
  - units after a number (5 km, 16 GB, 20 °C);
  - any other digits as a cardinal.
- **Symbols**: ``&``, ``@``, ``+``, ``=``, ``~`` and ``#`` before a number; a spaced dash is a
  pause (a comma).

The job runner applies it to each segment after ``segments.split_segments`` has cut the text as
the caller wrote it, so a segment's range still points into that text. The rule's name is part
of the render fingerprint (``RenderFingerprint.text_rule``) and of the job's seed, so the same
text, release, settings and rule render the same bytes, and a changed rule is a new
fingerprint. Callers that split or normalize on their side (parley) can pin the rule's test
vectors in ``contracts/speech-text.v1/``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from typing import Final

SPOKEN_TEXT_RULE: Final = "voice-lab.spoken-text/v1"

_ONES: Final = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS: Final = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_SCALES: Final = ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand"))
_ORDINAL_WORDS: Final = {
    "one": "first",
    "two": "second",
    "three": "third",
    "five": "fifth",
    "eight": "eighth",
    "nine": "ninth",
    "twelve": "twelfth",
}
_MONTHS: Final = (
    "January February March April May June July August September October November December"
).split()
#: Above this, digits are read one by one rather than as a cardinal.
_MAX_CARDINAL: Final = 10**15 - 1


def cardinal(number: int) -> str:
    """``number`` in words ("one thousand two hundred thirty-four"); a negative one with
    "minus"; past ``_MAX_CARDINAL``, digit by digit."""
    if number < 0:
        return f"minus {cardinal(-number)}"
    if number > _MAX_CARDINAL:
        return " ".join(_ONES[int(digit)] for digit in str(number))
    if number < 20:
        return _ONES[number]
    if number < 100:
        tens, ones = divmod(number, 10)
        return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        return f"{_ONES[hundreds]} hundred" + (f" {cardinal(rest)}" if rest else "")
    for scale, name in _SCALES:
        if number >= scale:
            high, rest = divmod(number, scale)
            return f"{cardinal(high)} {name}" + (f" {cardinal(rest)}" if rest else "")
    raise AssertionError(number)  # pragma: no cover - every number below 1000 returned above


def ordinal(number: int) -> str:
    """``number`` as an ordinal in words ("twenty-first")."""
    words = cardinal(number)
    head, separator, last = words.rpartition("-" if "-" in words.split(" ")[-1] else " ")
    if last in _ORDINAL_WORDS:
        last = _ORDINAL_WORDS[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last += "th"
    return f"{head}{separator}{last}"


def year(number: int) -> str:
    """A year as it is said: "nineteen ninety-nine", "two thousand five", "twenty twenty-six"."""
    century, rest = divmod(number, 100)
    if 2000 <= number <= 2009:
        return cardinal(number)
    if rest == 0:
        return f"{cardinal(century)} hundred"
    if rest < 10:
        return f"{cardinal(century)} oh {cardinal(rest)}"
    return f"{cardinal(century)} {cardinal(rest)}"


def _digits(text: str) -> int:
    return int(text.replace(",", ""))


def decimal(text: str) -> str:
    """A written number ("1,234.5", "-0.25") in words, its fraction digit by digit."""
    sign = "minus " if text.startswith(("-", "−")) else ""
    whole, _, fraction = text.lstrip("-−+").partition(".")
    words = cardinal(_digits(whole)) if whole else "zero"
    if fraction:
        words += " point " + " ".join(_ONES[int(digit)] for digit in fraction)
    return sign + words


# -- the rule's steps, in order ------------------------------------------------------------------

_MARKDOWN: Final = (
    (re.compile(r"```[a-zA-Z0-9_-]*\n?"), ""),
    (re.compile(r"!?\[([^\]]*)\]\([^)\s]*\)"), r"\1"),
    (re.compile(r"(\*\*|__)(.+?)\1"), r"\2"),
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"), r"\1"),
    (re.compile(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])"), r"\1"),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+", re.MULTILINE), ""),
    (re.compile(r"^[ \t]*>[ \t]?", re.MULTILINE), ""),
    (re.compile(r"^[ \t]*[-*+][ \t]+", re.MULTILINE), ""),
    (re.compile(r"[ \t]*\|[ \t]*"), ", "),
)
_EMAIL: Final = re.compile(r"\b([\w.+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)\b")
_URL: Final = re.compile(
    r"\b(?:https?://|www\.)(?:www\.)?([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?::\d+)?"
    r"(?:[/?#][^\s)\]]*[^\s)\].,;:!?])?/?"
)
_ABBREVIATIONS: Final = (
    (re.compile(r"\bDr\.(?=\s)"), "Doctor"),
    (re.compile(r"\bMr\.(?=\s)"), "Mister"),
    (re.compile(r"\bMrs\.(?=\s)"), "Missus"),
    (re.compile(r"\bMs\.(?=\s)"), "Miz"),
    (re.compile(r"\bProf\.(?=\s)"), "Professor"),
    (re.compile(r"\bJr\.(?=[\s,]|$)"), "Junior"),
    (re.compile(r"\bSr\.(?=[\s,]|$)"), "Senior"),
    (re.compile(r"\be\.g\.(?=[\s,]|$)", re.IGNORECASE), "for example"),
    (re.compile(r"\bi\.e\.(?=[\s,]|$)", re.IGNORECASE), "that is"),
    (re.compile(r"\bvs\.?(?=\s)", re.IGNORECASE), "versus"),
    (re.compile(r"\bNo\.\s*(?=\d)"), "number "),
)
_CURRENCY: Final = re.compile(r"([$€£])\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?\b")
_CURRENCY_NAMES: Final = {"$": ("dollar", "cent"), "€": ("euro", "cent"), "£": ("pound", "penny")}
_PERCENT: Final = re.compile(r"(?<![\w.])([-−]?\d+(?:\.\d+)?)\s?%")
_TIME: Final = re.compile(
    r"\b([01]?\d|2[0-3]):([0-5]\d)(?:\s?([AaPp])\.?\s?[Mm]\.?(?=[\s,.;:!?]|$))?"
)
_MERIDIEM: Final = re.compile(r"\b(\d{1,2})\s?([AaPp])\.?\s?[Mm]\.?(?=[\s,.;:!?]|$)")
_ISO_DATE: Final = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_ORDINAL: Final = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.IGNORECASE)
_UNITS: Final = {
    "km/h": ("kilometer per hour", "kilometers per hour"),
    "mph": ("mile per hour", "miles per hour"),
    "km": ("kilometer", "kilometers"),
    "cm": ("centimeter", "centimeters"),
    "mm": ("millimeter", "millimeters"),
    "kg": ("kilogram", "kilograms"),
    "lb": ("pound", "pounds"),
    "lbs": ("pound", "pounds"),
    "°C": ("degree Celsius", "degrees Celsius"),
    "°F": ("degree Fahrenheit", "degrees Fahrenheit"),
    "ms": ("millisecond", "milliseconds"),
    "KB": ("kilobyte", "kilobytes"),
    "MB": ("megabyte", "megabytes"),
    "GB": ("gigabyte", "gigabytes"),
    "TB": ("terabyte", "terabytes"),
    "Hz": ("hertz", "hertz"),
    "kHz": ("kilohertz", "kilohertz"),
    "MHz": ("megahertz", "megahertz"),
    "GHz": ("gigahertz", "gigahertz"),
}
_UNIT: Final = re.compile(
    r"(?<![\w.])([-−]?\d{1,3}(?:,\d{3})+|[-−]?\d+(?:\.\d+)?)\s?("
    + "|".join(re.escape(unit) for unit in sorted(_UNITS, key=len, reverse=True))
    + r")(?![\w/])"
)
_YEAR: Final = re.compile(r"(?<![\w.,$€£-])(1[1-9]\d\d|20\d\d)(?![\w.,%:]|\s?(?:[$€£%]))")
_NUMBER: Final = re.compile(r"(?<![\w.])([-−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-−]?\d+(?:\.\d+)?)")
_SYMBOLS: Final = (
    (re.compile(r"\s&\s"), " and "),
    (re.compile(r"\s@\s"), " at "),
    (re.compile(r"\s\+\s"), " plus "),
    (re.compile(r"\s=\s"), " equals "),
    (re.compile(r"~\s?(?=\d)"), "about "),
    (re.compile(r"#\s?(?=\d)"), "number "),
    (re.compile(r"(?<=[.!?])\s[-–—]\s"), " "),
    (re.compile(r"\s[-–—]\s"), ", "),
)


_ETC: Final = re.compile(r"\betc\.", re.IGNORECASE)
_SENTENCE_FOLLOWS: Final = re.compile(r"\s*(?:$|\n|\s[A-Z\"'“‘(])")


def _period_if_sentence_ends(match: re.Match[str]) -> str:
    """ "." when ``match`` consumed a full stop that also ends its sentence (the text ends, a
    line ends, or a capital follows), else nothing: "7am." keeps its stop, "7 a.m. today"
    gains none."""
    if not match[0].endswith("."):
        return ""
    return "." if _SENTENCE_FOLLOWS.match(match.string, match.end()) else ""


def _host(host: str) -> str:
    return " dot ".join(host.lower().split("."))


def _currency(match: re.Match[str]) -> str:
    unit, minor = _CURRENCY_NAMES[match[1]]
    whole = _digits(match[2])
    words = f"{cardinal(whole)} {unit}{'' if whole == 1 else 's'}"
    if match[3]:
        cents = int(match[3].ljust(2, "0"))
        if cents:
            plural = "pence" if minor == "penny" else "cents"
            words += f" and {cardinal(cents)} {minor if cents == 1 else plural}"
    return words


def _meridiem(letter: str | None) -> str:
    return "" if not letter else (" A M" if letter.lower() == "a" else " P M")


def _time(match: re.Match[str]) -> str:
    hour, minute = int(match[1]), int(match[2])
    if minute == 0:
        words = f"{cardinal(hour)} o'clock" if not match[3] else cardinal(hour)
    elif minute < 10:
        words = f"{cardinal(hour)} oh {cardinal(minute)}"
    else:
        words = f"{cardinal(hour)} {cardinal(minute)}"
    return words + _meridiem(match[3]) + _period_if_sentence_ends(match)


def _iso_date(match: re.Match[str]) -> str:
    month, day = int(match[2]), int(match[3])
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return match[0]
    return f"{_MONTHS[month - 1]} {ordinal(day)}, {year(int(match[1]))}"


def _unit(match: re.Match[str]) -> str:
    singular, plural = _UNITS[match[2]]
    value = match[1]
    one = value.lstrip("+") in {"1", "1.0"}
    return f"{decimal(value)} {singular if one else plural}"


def _replace(
    pattern: re.Pattern[str], replacement: Callable[[re.Match[str]], str], text: str
) -> str:
    return pattern.sub(replacement, text)


def _is_pictograph(character: str) -> bool:
    code = ord(character)
    return (
        0x1F000 <= code <= 0x1FAFF
        or 0x2600 <= code <= 0x27BF
        or 0x2B00 <= code <= 0x2BFF
        or code in (0x200D, 0xFE0E, 0xFE0F, 0x20E3)
        or (unicodedata.category(character) == "So" and code > 0x2100)
    )


def spoken(text: str) -> str:
    """``text`` as the words the model reads, under ``SPOKEN_TEXT_RULE``.

    Pure and deterministic: the same text always gives the same words. Text that holds nothing
    the rule changes comes back with its white space collapsed and nothing else changed.
    """
    for pattern, replacement in _MARKDOWN:
        text = pattern.sub(replacement, text)
    text = _EMAIL.sub(lambda match: f"{match[1]} at {_host(match[2])}", text)
    text = _URL.sub(lambda match: _host(match[1]), text)
    text = "".join(character for character in text if not _is_pictograph(character))
    for pattern, word in _ABBREVIATIONS:
        text = pattern.sub(word, text)
    text = _replace(_ETC, lambda m: "et cetera" + _period_if_sentence_ends(m), text)
    for pattern, word in _SYMBOLS:
        text = pattern.sub(word, text)
    text = _replace(_ISO_DATE, _iso_date, text)
    text = _replace(_TIME, _time, text)
    text = _replace(
        _MERIDIEM,
        lambda m: cardinal(int(m[1])) + _meridiem(m[2]) + _period_if_sentence_ends(m),
        text,
    )
    text = _replace(_CURRENCY, _currency, text)
    text = _replace(_PERCENT, lambda m: f"{decimal(m[1])} percent", text)
    text = _replace(_UNIT, _unit, text)
    text = _replace(_ORDINAL, lambda m: ordinal(int(m[1])), text)
    text = _replace(_YEAR, lambda m: year(int(m[1])), text)
    text = _replace(_NUMBER, lambda m: decimal(m[1]), text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([,.;:!?])", r"\1", text)
    return re.sub(r" *\n[ \n]*", "\n", text).strip()


# -- the published vectors (contracts/speech-text.v1/vectors.json) -------------------------------

#: The texts the vectors cover: each step of the rule, and the splitter's abbreviations.
VECTOR_TEXTS: Final = (
    ("abbreviation", "Please talk to Dr. Smith about the plan. Then call Mr. Jones.", 500),
    ("initials", "We read J. R. R. Tolkien last year. It was long.", 500),
    ("latin", "Bring fruit, e.g. apples, i.e. food, etc. Then rest a little.", 500),
    ("money", "It costs $1,234.56, about 12.5% more than £1.01 or €2.", 500),
    ("time-and-date", "Meet at 3:30 p.m. on 2026-12-08, not 3:05. Leave at 7 a.m. today.", 500),
    ("numbers", "In 1999 we had 4096 files, -3 errors and the 21st run of 3.14 seconds.", 500),
    ("units", "It used 16 GB and 5 km, weighed 1 kg and ran at 20 °C.", 500),
    ("markdown", "See **this** and [the docs](https://example.com/a/b) 🎉!\n- one item", 500),
    ("contact", "Mail cole@example.org or visit https://www.example.com/x today.", 500),
    ("symbols", "Ask for No. 5 vs. No. 6 & ~20 of #3 - or more, please.", 500),
    ("long", "A long sentence, with several clauses; it is cut at a comma within the limit.", 40),
)


def vectors() -> dict[str, object]:
    """The vectors document: each text's segments (as ``segments.split_segments`` cuts them,
    with their ranges) and each segment's speakable text."""
    from .segments import split_segments

    return {
        "rule": SPOKEN_TEXT_RULE,
        "vectors": [
            {
                "name": name,
                "text": text,
                "max_bytes": max_bytes,
                "segments": [
                    {"text": s.text, "start": s.start, "end": s.end, "spoken": spoken(s.text)}
                    for s in split_segments(text, max_bytes=max_bytes)
                ],
            }
            for name, text, max_bytes in VECTOR_TEXTS
        ],
    }


def main(argv: list[str] | None = None) -> int:
    """``python -m cole_voice_lab.speech.spoken_text vectors``: print the vectors document
    (written to ``contracts/speech-text.v1/vectors.json``, which a test holds equal)."""
    import json
    import sys

    arguments = sys.argv[1:] if argv is None else argv
    if arguments != ["vectors"]:
        sys.stderr.write("usage: python -m cole_voice_lab.speech.spoken_text vectors\n")
        return 2
    sys.stdout.write(json.dumps(vectors(), ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
