"""The journey's human judgements, kept in the library (review #155, Q2).

@canonical journey_state_records -- the owner's verdicts on his memos (the corpus browser's
``corpus-browser-state.json``), the referee's verdicts (``referee-state.json``) and his goals
(``goals-state.json``) live in the journey's state directory (``/data/voice-lab/state/journey``),
outside the asset root. Neither the lab's btrfs snapshots nor the vault carried them, and
unlike every derived artifact they cannot be computed again (docs/design/PHASE-3-LOG.md,
follow-ups).

``voice-lab vault journey-state`` copies each of the three files that changed into
``provenance/journey-state/`` in the library, a ``records`` path
(``library_classification``: ``journey-state``). The lab's snapshots then keep it, and the next
vault push seals it like any record, under the classes every destination already copies. The
laptop's copier runs it first (``ExecStartPre=``). A copy is the file's exact bytes, written
atomically (a hidden ``.<name>.tmp-<16 hex>`` temporary renamed into place, which the vault
never copies) and owner-only. Nothing is deleted: a file that disappears from the state
directory keeps its last copy. Restoring is copying the three files back
(docs/LIBRARY_VAULT.md, "Restore").
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from .canonical import fsync_directory, open_regular_no_follow
from .errors import SecurityError
from .paths import AssetLayout

#: The library directory that holds the copies (a ``records`` path).
JOURNEY_STATE_RECORDS: Final = "provenance/journey-state"
#: The journey's state files that hold human judgements (``journey.browser``'s names; the
#: watcher's own ``watchd-state.json`` is computed again and stays out).
JOURNEY_STATE_FILES: Final = (
    "corpus-browser-state.json",
    "referee-state.json",
    "goals-state.json",
)
#: The PC's journey state directory (the stack's ``VOICE_JOURNEY_STATE_DIR``).
DEFAULT_JOURNEY_STATE_DIR: Final = Path("/data/voice-lab/state/journey")
#: A state file larger than this is refused, not copied (they are kilobytes today).
MAX_STATE_BYTES: Final = 64 * 1024 * 1024


class JourneyStateError(SecurityError):
    """A state file that is not a regular file within its size bound."""


@dataclass(frozen=True, slots=True)
class JourneyStateCopy:
    """What one pass did with each of ``JOURNEY_STATE_FILES``."""

    copied: tuple[str, ...]
    unchanged: tuple[str, ...]
    missing: tuple[str, ...]


def _read(path: Path) -> bytes | None:
    """The file's bytes, or ``None`` when it does not exist.

    Raises: ``JourneyStateError`` for a link, a special file or a file over the bound.
    """
    if not os.path.lexists(path):
        return None
    try:
        with open_regular_no_follow(path) as stream:
            data = stream.read(MAX_STATE_BYTES + 1)
    except SecurityError as error:
        raise JourneyStateError(str(error)) from error
    if len(data) > MAX_STATE_BYTES:
        raise JourneyStateError(f"{path} is larger than {MAX_STATE_BYTES} bytes")
    return data


def _replace(target: Path, data: bytes) -> None:
    temporary = target.parent / f".{target.name}.tmp-{secrets.token_hex(8)}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    fsync_directory(target.parent)


def keep_journey_state(layout: AssetLayout, state_dir: Path) -> JourneyStateCopy:
    """Copy each journey state file whose bytes differ from its copy into the library.

    Params: ``layout`` (the library); ``state_dir`` (the journey's state directory; a missing
    directory means every file is missing, which is not an error).
    Raises: ``JourneyStateError`` for a state file or a copy that is not a regular file within
    the bound; ``OSError`` when the library cannot be written.
    """
    records = layout.root / JOURNEY_STATE_RECORDS
    copied: list[str] = []
    unchanged: list[str] = []
    missing: list[str] = []
    for name in JOURNEY_STATE_FILES:
        data = _read(state_dir / name)
        if data is None:
            missing.append(name)
            continue
        target = records / name
        if _read(target) == data:
            unchanged.append(name)
            continue
        records.mkdir(mode=0o700, parents=True, exist_ok=True)
        _replace(target, data)
        copied.append(name)
    return JourneyStateCopy(tuple(copied), tuple(unchanged), tuple(missing))
