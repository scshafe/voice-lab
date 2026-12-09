# speech-text.v1: how voice-lab's speech API reads a text

What the speech API does to a request's text before F5-TTS reads it (review #155, Q3;
docs/SPEECH_API.md §7), for callers that split or normalize text on their side (parley) and want
the same result.

- **The rule:** `voice-lab.spoken-text/v1` (`src/cole_voice_lab/speech/spoken_text.py`). It
  changes no text the API stores or returns: segment events and ranges keep the caller's
  wording. The render ledger's fingerprint names the rule (`text_rule`), and the job's seed
  includes it.
- **The splitter** (`speech/segments.py`) cuts the text as written:
  - at `.`, `!`, `?` and `…` followed by white space, and at line breaks;
  - never after an abbreviation or an initial ("Dr. Smith", "J. R. R.", "e.g."), and after
    "etc.", "a.m.", "p.m." or "No." only when a capital follows;
  - a fragment under 12 characters joins the next sentence;
  - a sentence over the family's byte limit is cut at its last comma, semicolon or colon.

  Each segment is then made speakable on its own.
- **`vectors.json`:** for each text, the segments with their ranges (code points into the text,
  end exclusive) and each segment's speakable text. A test holds the file equal to what the code
  produces (`tests/test_speech_spoken_text.py`); regenerate it with
  `python -m cole_voice_lab.speech.spoken_text vectors > contracts/speech-text.v1/vectors.json`.

A changed rule is a new version: `voice-lab.spoken-text/v2` and `speech-text.v2`, never an edit
of this one.
