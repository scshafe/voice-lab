"""The spoken-text rule (review #155, Q3; speech.spoken_text): what the model reads.

Pure functions only; the job runner's use of it is in tests/test_speech_jobs.py.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cole_voice_lab.canonical import canonical_json_bytes
from cole_voice_lab.speech.contracts import F5RenderSettings, FileDigest, RenderFingerprint
from cole_voice_lab.speech.segments import job_seed, split_segments
from cole_voice_lab.speech.spoken_text import (
    SPOKEN_TEXT_RULE,
    cardinal,
    decimal,
    ordinal,
    spoken,
    year,
)

VECTORS = Path(__file__).resolve().parents[1] / "contracts" / "speech-text.v1" / "vectors.json"


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (0, "zero"),
        (7, "seven"),
        (13, "thirteen"),
        (40, "forty"),
        (42, "forty-two"),
        (100, "one hundred"),
        (101, "one hundred one"),
        (1_000, "one thousand"),
        (1_234, "one thousand two hundred thirty-four"),
        (1_000_000, "one million"),
        (2_000_000_017, "two billion seventeen"),
        (-3, "minus three"),
        (10**15, "one zero zero zero zero zero zero zero zero zero zero zero zero zero zero zero"),
    ],
)
def test_cardinals(number: int, words: str) -> None:
    assert cardinal(number) == words


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (1, "first"),
        (2, "second"),
        (3, "third"),
        (5, "fifth"),
        (8, "eighth"),
        (9, "ninth"),
        (12, "twelfth"),
        (20, "twentieth"),
        (21, "twenty-first"),
        (100, "one hundredth"),
        (103, "one hundred third"),
    ],
)
def test_ordinals(number: int, words: str) -> None:
    assert ordinal(number) == words


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (1999, "nineteen ninety-nine"),
        (1900, "nineteen hundred"),
        (1905, "nineteen oh five"),
        (2000, "two thousand"),
        (2005, "two thousand five"),
        (2010, "twenty ten"),
        (2026, "twenty twenty-six"),
    ],
)
def test_years(number: int, words: str) -> None:
    assert year(number) == words


def test_decimals() -> None:
    assert decimal("3.14") == "three point one four"
    assert decimal("1,234.5") == "one thousand two hundred thirty-four point five"
    assert decimal("-0.25") == "minus zero point two five"


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("Please talk to Dr. Smith about it.", "Please talk to Doctor Smith about it."),
        (
            "It costs $1,234.56, about 12.5% more.",
            "It costs one thousand two hundred thirty-four dollars and fifty-six cents, about "
            "twelve point five percent more.",
        ),
        ("It was £1.01 or €2.", "It was one pound and one penny or two euros."),
        (
            "Meet at 3:30 p.m. on 2026-12-08, not 3:05.",
            "Meet at three thirty P M on December eighth, twenty twenty-six, not three oh five.",
        ),
        ("At 3:00 and 7am.", "At three o'clock and seven A M."),
        ("Leave at 7 a.m. today", "Leave at seven A M today"),
        ("Leave at 7 a.m. Then rest.", "Leave at seven A M. Then rest."),
        (
            "The 21st run used 16 GB, 5 km and 1 kg at 20 °C.",
            "The twenty-first run used sixteen gigabytes, five kilometers and one kilogram at "
            "twenty degrees Celsius.",
        ),
        (
            "In 1999 we had 4096 files and -3 errors.",
            "In nineteen ninety-nine we had four thousand ninety-six files and minus three errors.",
        ),
        (
            "See **this**, *that* and [the docs](https://example.com/a/b) 🎉!",
            "See this, that and the docs!",
        ),
        (
            "Mail cole@example.org or visit https://www.example.com/x.",
            "Mail cole at example dot org or visit example dot com.",
        ),
        (
            "- one item\n# A heading\n> a quote with `code`",
            "one item\nA heading\na quote with code",
        ),
        (
            "Fruit, e.g. apples, i.e. food, etc. Then No. 5 vs. No. 6 & ~20 #3.",
            "Fruit, for example apples, that is food, et cetera. Then number five versus number "
            "six and about twenty number three.",
        ),
        ("Pears, etc., and more.", "Pears, et cetera, and more."),
        ("Plain words stay   as they are.", "Plain words stay as they are."),
    ],
)
def test_written_text_becomes_speakable(text: str, words: str) -> None:
    assert spoken(text) == words


def test_the_rule_is_deterministic_and_idempotent_on_its_own_output() -> None:
    text = "Dr. Smith paid $5 on 2026-12-08 at 3:30 p.m. for 2 GB."
    once = spoken(text)
    assert spoken(text) == once
    assert spoken(once) == once


def test_the_rule_is_part_of_the_seed() -> None:
    plain = job_seed("a" * 64, "b" * 64, "c" * 64)
    ruled = job_seed("a" * 64, "b" * 64, "c" * 64, SPOKEN_TEXT_RULE)
    assert plain != ruled == job_seed("a" * 64, "b" * 64, "c" * 64, SPOKEN_TEXT_RULE)
    assert ruled != job_seed("a" * 64, "b" * 64, "c" * 64, "voice-lab.spoken-text/v2")


def test_a_fingerprint_without_the_rule_keeps_its_bytes() -> None:
    fingerprint = RenderFingerprint(
        model_family="f5-tts",
        backend="f5-tts-resident",
        files=(FileDigest(role="checkpoint", sha256="a" * 64),),
        runtime={},
        device="cuda",
        native_sample_rate_hz=24_000,
        seeded=True,
        settings=F5RenderSettings(nfe_steps=32),
        voice_lab_version="0.1.0",
    )
    data = canonical_json_bytes(fingerprint)
    assert b"text_rule" not in data
    assert canonical_json_bytes(RenderFingerprint.model_validate_json(data)) == data
    ruled = fingerprint.model_copy(update={"text_rule": SPOKEN_TEXT_RULE})
    assert json.loads(canonical_json_bytes(ruled))["text_rule"] == SPOKEN_TEXT_RULE


def test_the_published_vectors_are_the_codes() -> None:
    """contracts/speech-text.v1/vectors.json: what a caller (parley) may pin. Each vector is
    the text, its segments as the runner cuts them (with their ranges) and each segment's
    speakable text; regenerate with ``python -m cole_voice_lab.speech.spoken_text vectors``."""
    document = json.loads(VECTORS.read_text(encoding="utf-8"))
    assert document["rule"] == SPOKEN_TEXT_RULE
    for vector in document["vectors"]:
        segments = split_segments(vector["text"], max_bytes=vector["max_bytes"])
        assert [
            {"text": s.text, "start": s.start, "end": s.end, "spoken": spoken(s.text)}
            for s in segments
        ] == vector["segments"], vector["name"]
