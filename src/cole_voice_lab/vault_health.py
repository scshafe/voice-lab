"""How old each vault copy is, and which are stale (design §4.3 "Staleness"; review #155, Q2).

@canonical vault_health -- one report, from this host's records alone (no vault is asked and
nothing is written), for ``voice-lab vault staleness`` (and its daily ``--check`` unit) and the
API's ``GET /api/v1/status``. A copy is as old as the last time a push found it holding the
library (``library_generations.read_freshness``). A destination with a threshold is flagged once
its copy is older, or when nothing was ever copied there:

- the laptop, copied nightly: after 36 hours, so one failed night shows the next day;
- the Air, pushed weekly and often asleep or away: after 14 days.

``--stale-after DESTINATION=DURATION`` overrides either, or sets one for another destination.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Final

from .library_generations import read_freshness
from .paths import AssetLayout
from .storage_binding import read_library_identity, vault_destinations
from .storage_contracts import DestinationStaleness, VaultStaleness

DEFAULT_STALE_AFTER: Final[Mapping[str, timedelta]] = MappingProxyType(
    {"laptop": timedelta(hours=36), "air": timedelta(days=14)}
)


def _seconds(value: timedelta | None) -> int | None:
    return None if value is None else max(0, int(value.total_seconds()))


def vault_staleness(
    layout: AssetLayout,
    *,
    now: datetime,
    stale_after: Mapping[str, timedelta] | None = None,
) -> VaultStaleness:
    """The age of every destination's copy at ``now``; ``stale_after`` adds to or overrides
    ``DEFAULT_STALE_AFTER``.

    Raises: ``StorageIntegrityError`` for an unsafe or invalid local record.
    """
    thresholds = dict(DEFAULT_STALE_AFTER) | dict(stale_after or {})
    identity = read_library_identity(layout)
    rows: list[DestinationStaleness] = []
    if identity is not None:
        for destination in vault_destinations(layout):
            rows.append(_row(layout, identity.library_id, destination, thresholds, now))
    stale = tuple(row.destination for row in rows if row.stale)
    return VaultStaleness(
        library_id=None if identity is None else identity.library_id,
        checked_at=now,
        destinations=tuple(rows),
        stale=stale,
        ok=not stale,
    )


def _row(
    layout: AssetLayout,
    library_id: str,
    destination: str,
    thresholds: Mapping[str, timedelta],
    now: datetime,
) -> DestinationStaleness:
    freshness = read_freshness(layout, library_id, destination)
    age = freshness.age(now)
    threshold = thresholds.get(destination)
    return DestinationStaleness(
        destination=destination,
        generation=freshness.generation,
        manifest_sha256=freshness.manifest_sha256,
        created_at=freshness.created_at,
        current_at=freshness.current_at,
        verified_at=freshness.verified_at,
        age_seconds=_seconds(age),
        stale_after_seconds=_seconds(threshold),
        stale=None if threshold is None else age is None or age > threshold,
    )


VAULT_HEALTH_SCHEMA_MODELS: Final = {"vault-staleness": VaultStaleness}
