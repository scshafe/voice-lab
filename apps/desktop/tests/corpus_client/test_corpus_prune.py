"""Pruning an accepted take's upload package (review #155, Q5): opt-in, only once the PC has
accepted the take, and never the take's own audio."""

from __future__ import annotations

from pathlib import Path

import pytest
from voice_lab_desktop.config import Config, ConfigError, load_config

from .corpus_rig import PC, client, record, uploaded_take


def test_the_package_stays_by_default(data_dir: Path, pc: PC, library: object) -> None:
    corpus = client(data_dir, pc)
    take = uploaded_take(corpus, pc, seed=1)
    assert take.sync.upload == "accepted"
    assert take.package.is_dir() and take.audio.is_file()


def test_an_accepted_take_loses_its_package_and_keeps_its_audio(
    data_dir: Path, pc: PC, library: object
) -> None:
    corpus = client(data_dir, pc)
    corpus.spool.prune_packages = lambda: True
    take = uploaded_take(corpus, pc, seed=2)
    assert take.sync.upload == "accepted" and take.sync.receipt is not None
    assert not take.package.exists()
    assert take.audio.is_file()  # the take itself is untouched: playback and review still work


def test_the_backlog_is_pruned_once_and_a_queued_take_keeps_its_package(
    data_dir: Path, pc: PC, library: object
) -> None:
    corpus = client(data_dir, pc)
    accepted = uploaded_take(corpus, pc, seed=3)
    queued = record(corpus, pc.catalog[1].suite.prompts[4].prompt_id, seed=4)
    assert corpus.spool.take(queued.take_id).sync.upload == "queued"
    count, freed = corpus.spool.prune_accepted_packages()
    assert count == 1 and freed > 0
    assert not accepted.package.exists() and accepted.audio.is_file()
    assert corpus.spool.take(queued.take_id).package.is_dir()  # not accepted: kept
    assert corpus.spool.prune_package(queued.take_id) == 0
    assert corpus.spool.prune_accepted_packages() == (0, 0)
    assert corpus.spool.prune_package("take-" + "0" * 64) == 0  # no such take


def test_the_setting_is_off_by_default_and_read_from_the_file(tmp_path: Path) -> None:
    assert Config().prune_uploaded_packages is False
    file = tmp_path / "config.toml"
    file.write_text("prune_uploaded_packages = true\n")
    assert load_config(file, {}).prune_uploaded_packages is True
    file.write_text('prune_uploaded_packages = "yes"\n')
    with pytest.raises(ConfigError, match="prune_uploaded_packages"):
        load_config(file, {})
    with pytest.raises(ConfigError, match="prune_uploaded_packages must be true or false"):
        Config(prune_uploaded_packages="yes").validated()  # type: ignore[arg-type]
