"""The journey's human judgements kept in the library (review #155, Q2; journey_state_records).

On temporary directories only: the state files are synthetic, and no vault is asked.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from cole_voice_lab.cli import main
from cole_voice_lab.journey import browser
from cole_voice_lab.journey_state_records import (
    JOURNEY_STATE_FILES,
    JOURNEY_STATE_RECORDS,
    MAX_STATE_BYTES,
    JourneyStateError,
    keep_journey_state,
)
from cole_voice_lab.library_classification import classify
from cole_voice_lab.paths import AssetLayout

VERDICTS = b'{"schemaVersion":"voice-journey.corpus-browser-state.v1","verdicts":[]}\n'
GOALS = b'{"version":"voice-journey.goals-state.v1","goals":[{"id":"g1"}]}\n'


@pytest.fixture
def layout(tmp_path: Path) -> AssetLayout:
    return AssetLayout.initialize(tmp_path / "lab")


@pytest.fixture
def state(tmp_path: Path) -> Path:
    directory = tmp_path / "state" / "journey"
    directory.mkdir(parents=True)
    (directory / "corpus-browser-state.json").write_bytes(VERDICTS)
    (directory / "goals-state.json").write_bytes(GOALS)
    (directory / "watchd-state.json").write_text("{}")  # the watcher's own: never copied
    return directory


def test_the_names_are_the_journeys_and_every_copy_is_a_record() -> None:
    assert JOURNEY_STATE_FILES == (
        browser.STATE_NAME,
        browser.REFEREE_STATE_NAME,
        browser.GOALS_STATE_NAME,
    )
    for name in JOURNEY_STATE_FILES:
        rule = classify(f"{JOURNEY_STATE_RECORDS}/{name}").rule
        assert (rule.name, rule.disposition) == ("journey-state", "records")
    temporary = classify(f"{JOURNEY_STATE_RECORDS}/.goals-state.json.tmp-0123456789abcdef").rule
    assert not temporary.copied


def test_changed_files_are_copied_byte_for_byte_and_unchanged_ones_left(
    layout: AssetLayout, state: Path
) -> None:
    records = layout.root / JOURNEY_STATE_RECORDS
    first = keep_journey_state(layout, state)
    assert first.copied == ("corpus-browser-state.json", "goals-state.json")
    assert (first.unchanged, first.missing) == ((), ("referee-state.json",))
    assert (records / "goals-state.json").read_bytes() == GOALS
    assert (records / "goals-state.json").stat().st_mode & 0o777 == 0o600
    assert sorted(path.name for path in records.iterdir()) == [
        "corpus-browser-state.json",
        "goals-state.json",
    ]
    again = keep_journey_state(layout, state)
    assert again.copied == () and again.unchanged == first.copied
    (state / "goals-state.json").write_bytes(GOALS.replace(b"g1", b"g2"))
    changed = keep_journey_state(layout, state)
    assert changed.copied == ("goals-state.json",)
    assert b"g2" in (records / "goals-state.json").read_bytes()


def test_a_file_that_disappears_keeps_its_last_copy(layout: AssetLayout, state: Path) -> None:
    keep_journey_state(layout, state)
    (state / "goals-state.json").unlink()
    result = keep_journey_state(layout, state)
    assert "goals-state.json" in result.missing
    assert (layout.root / JOURNEY_STATE_RECORDS / "goals-state.json").read_bytes() == GOALS


def test_a_missing_state_directory_copies_nothing(layout: AssetLayout, tmp_path: Path) -> None:
    result = keep_journey_state(layout, tmp_path / "absent")
    assert (result.copied, result.missing) == ((), JOURNEY_STATE_FILES)
    assert not (layout.root / JOURNEY_STATE_RECORDS).exists()


def test_a_link_or_an_oversized_file_is_refused(
    layout: AssetLayout, state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    os.symlink(outside, state / "referee-state.json")
    with pytest.raises(JourneyStateError):
        keep_journey_state(layout, state)
    (state / "referee-state.json").unlink()
    monkeypatch.setattr("cole_voice_lab.journey_state_records.MAX_STATE_BYTES", 8)
    with pytest.raises(JourneyStateError, match="larger than"):
        keep_journey_state(layout, state)
    assert MAX_STATE_BYTES == 64 * 1024 * 1024


def test_the_command_reports_each_file(layout: AssetLayout, state: Path, capsys: Any) -> None:
    arguments = ["vault", "journey-state", "--asset-root", str(layout.root)]
    assert main([*arguments, "--state-dir", str(state)]) == 0
    assert capsys.readouterr().out == (
        "copied: corpus-browser-state.json, goals-state.json\nmissing: referee-state.json\n"
    )
    assert main([*arguments, "--state-dir", str(state), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "copied": [],
        "unchanged": ["corpus-browser-state.json", "goals-state.json"],
        "missing": ["referee-state.json"],
    }
