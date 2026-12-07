"""The PC's host-unit failures, recorded where the owner sees them (review #155, Q2).

@canonical host_alerts -- each unit of the PC that must not fail silently (the vault copiers
and the daily staleness check, ``deploy/host-manual/``) names ``voice-lab-alert.service`` in
``OnFailure=``. That unit runs ``voice-lab alerts record``, which writes one record per failed
unit into the alerts directory (``/data/voice-lab/state/alerts``) from the ``MONITOR_*``
variables systemd gives an ``OnFailure=`` unit. A unit's next success removes its record
(``ExecStartPost=voice-lab alerts clear --unit …``), so the directory holds the units whose
last run failed. The API's ``GET /api/v1/status`` reads it, and the desktop app shows it.

Nothing is sent anywhere: the fleet has no notification sender this project may use yet
(docs/design/PHASE-3-LOG.md, follow-ups), so an alert waits where the owner looks.

A record is small, written atomically (a temporary file renamed over the record) and owner-only
(0600 in a 0700 directory); its name is the unit's, which must be one of voice-lab's own
(``voice-lab-*.service``), so no variable can choose another path.
"""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final, Literal

from pydantic import Field, ValidationError

from .models import ContractModel
from .storage_contracts import UtcTimestamp

HOST_ALERT_SCHEMA: Final = "voice-lab.host-alert/v1"
#: The PC's alerts directory (the API container mounts ``/data/voice-lab/state``).
DEFAULT_ALERTS_DIR: Final = Path("/data/voice-lab/state/alerts")
#: A unit whose failure may be recorded: one of voice-lab's own services, never a path.
UNIT_PATTERN: Final = re.compile(r"^voice-lab-[a-z0-9]+(?:-[a-z0-9]+)*\.service$")
#: More records than this in the directory are not read (a directory that grew is refused).
MAX_ALERTS: Final = 64
_MAX_RECORD_BYTES: Final = 4096
_SUFFIX: Final = ".json"


class HostAlert(ContractModel):
    """One unit whose last run failed, as systemd described the failure.

    ``result`` is ``$MONITOR_SERVICE_RESULT`` (``exit-code``, ``timeout``, ``signal``, …);
    ``exit_code`` and ``exit_status`` are ``$MONITOR_EXIT_CODE`` (``exited``, ``killed``, …)
    and ``$MONITOR_EXIT_STATUS``; ``invocation_id`` finds the run in the journal
    (``journalctl _SYSTEMD_INVOCATION_ID=…``). systemd leaves them unset when one handler run
    stands for several failures; the record then says ``unknown`` and holds no invocation.
    """

    schema_version: Literal["voice-lab.host-alert/v1"] = HOST_ALERT_SCHEMA
    unit: str = Field(pattern=UNIT_PATTERN.pattern, max_length=120)
    result: str = Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")
    exit_code: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{0,39}$")
    exit_status: str | None = Field(default=None, pattern=r"^[A-Za-z0-9+-]{1,40}$")
    invocation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    failed_at: UtcTimestamp


class AlertError(ValueError):
    """An alert that cannot be recorded or cleared as asked (a unit name not voice-lab's)."""


@dataclass(frozen=True, slots=True)
class AlertReading:
    """What the alerts directory holds.

    ``installed`` is False while the directory does not exist (the owner has not installed the
    alert units). ``unreadable`` counts records that are not valid alerts (a partial write is
    never one: records are renamed into place); they are reported, not hidden.
    """

    installed: bool
    alerts: tuple[HostAlert, ...]
    unreadable: int


def _variable(environment: Mapping[str, str], name: str) -> str | None:
    value = environment.get(name, "").strip()
    return value or None


def alert_from_environment(
    environment: Mapping[str, str], *, unit: str | None, now: datetime
) -> HostAlert:
    """The alert systemd's ``MONITOR_*`` variables describe (``unit`` overrides
    ``$MONITOR_UNIT``).

    Raises: ``AlertError`` when no voice-lab unit is named (neither ``unit`` nor
    ``$MONITOR_UNIT``) or the variables are not systemd's shapes.
    """
    name = unit or _variable(environment, "MONITOR_UNIT")
    if name is None or UNIT_PATTERN.fullmatch(name) is None:
        raise AlertError(f"not one of voice-lab's services: {name!r}")
    try:
        return HostAlert(
            unit=name,
            result=_variable(environment, "MONITOR_SERVICE_RESULT") or "unknown",
            exit_code=_variable(environment, "MONITOR_EXIT_CODE"),
            exit_status=_variable(environment, "MONITOR_EXIT_STATUS"),
            invocation_id=_variable(environment, "MONITOR_INVOCATION_ID"),
            failed_at=now,
        )
    except ValidationError as error:
        raise AlertError(f"systemd's description of the failure is malformed: {error}") from error


def record_alert(directory: Path, alert: HostAlert) -> Path:
    """Write ``alert`` as its unit's record (replacing an older one) and return its path.

    Raises: ``OSError`` when the directory is missing or unwritable: an alert that cannot be
    recorded fails its handler unit, which the journal then shows.
    """
    target = directory / f"{alert.unit}{_SUFFIX}"
    temporary = directory / f".{alert.unit}.{secrets.token_hex(8)}.tmp"
    data = (alert.model_dump_json(exclude_none=True) + "\n").encode()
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
    return target


def clear_alert(directory: Path, unit: str) -> bool:
    """Remove ``unit``'s record; True when there was one. A missing directory or record is
    nothing to clear, so a unit's success path never fails on it.

    The record is looked for before it is removed: a unit whose alerts directory is not
    installed sees its parent read-only (``ProtectSystem=strict``, an optional
    ``ReadWritePaths=-…``), where removing even an absent file answers ``EROFS``.

    Raises: ``AlertError`` for a unit name that is not voice-lab's; ``OSError`` when a record
    exists and cannot be removed.
    """
    if UNIT_PATTERN.fullmatch(unit) is None:
        raise AlertError(f"not one of voice-lab's services: {unit!r}")
    record = directory / f"{unit}{_SUFFIX}"
    if not os.path.lexists(record):
        return False
    try:
        record.unlink()
    except FileNotFoundError:
        return False
    return True


def read_alerts(directory: Path) -> AlertReading:
    """Every record in ``directory``, oldest failure first; it reads, and writes nothing.

    Raises: ``OSError`` for a directory that exists and cannot be listed.
    """
    try:
        names = sorted(
            entry.name
            for entry in os.scandir(directory)
            if entry.name.endswith(_SUFFIX) and not entry.name.startswith(".")
        )
    except FileNotFoundError:
        return AlertReading(installed=False, alerts=(), unreadable=0)
    alerts: list[HostAlert] = []
    unreadable = 0
    for name in names[:MAX_ALERTS]:
        alert = _read_record(directory / name)
        if alert is None or f"{alert.unit}{_SUFFIX}" != name:
            unreadable += 1
        else:
            alerts.append(alert)
    unreadable += max(0, len(names) - MAX_ALERTS)
    alerts.sort(key=lambda alert: (alert.failed_at, alert.unit))
    return AlertReading(installed=True, alerts=tuple(alerts), unreadable=unreadable)


def _read_record(path: Path) -> HostAlert | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        data = stream.read(_MAX_RECORD_BYTES + 1)
    if len(data) > _MAX_RECORD_BYTES:
        return None
    try:
        return HostAlert.model_validate_json(data)
    except ValidationError:
        return None


HOST_ALERT_SCHEMA_MODELS: Final = {"host-alert": HostAlert}
