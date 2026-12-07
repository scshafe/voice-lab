"""``GET /api/v1/status``: what the owner should know about the PC's own units (review #155, Q2).

@canonical api.status_routes -- one read-only answer, built per request from local records:

- ``vault``: every vault destination's copy and whether it is stale (``vault_health``: the
  laptop after 36 hours, the Air after 14 days), from the lab's own records, which the API
  container mounts read-only;
- ``alerts``: the host units whose last run failed (``host_alerts``), from the alerts
  directory under ``/data/voice-lab/state``.

Nothing is sent anywhere and nothing is written. A record that cannot be read is reported in
the answer (``vault_error``, ``unreadable_alerts``), never hidden behind a 500, so the owner
sees that something is wrong. Only a full-scope token reaches it: a corpus client's token is
refused by its allow-list (``api.client_scope``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Final

from ..canonical import canonical_json_bytes
from ..errors import VoiceLabError
from ..host_alerts import read_alerts
from ..models import utc_now
from ..paths import AssetLayout
from ..storage_contracts import VaultStaleness
from ..vault_health import vault_staleness
from .contracts import HostStatus
from .routing import RouteRefusal, RouteRequest, RouteResponse

STATUS_PATH: Final = "/api/v1/status"
_METHODS: Final = ("GET", "HEAD")


class StatusRoutes:
    """The ``/api/v1/status`` route over ``layout`` and ``alerts_dir``."""

    def __init__(
        self,
        layout: AssetLayout,
        alerts_dir: Path,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.layout = layout
        self.alerts_dir = alerts_dir
        self.clock = clock

    def __call__(self, request: RouteRequest) -> RouteResponse | None:
        if request.path != STATUS_PATH:
            return None
        if request.method not in _METHODS:
            raise RouteRefusal(405, "method_not_allowed", "this route answers GET, HEAD")
        if request.scope != "full":
            raise RouteRefusal(403, "client_scope", "a corpus client's token cannot reach this")
        return RouteResponse(
            status=200, route="status", body=canonical_json_bytes(self.status()) + b"\n"
        )

    def status(self) -> HostStatus:
        """The answer, read now."""
        now = self.clock()
        vault: VaultStaleness | None = None
        vault_error: str | None = None
        try:
            vault = vault_staleness(self.layout, now=now)
        except (VoiceLabError, ValueError, OSError) as error:
            vault_error = _text(error)
        try:
            reading = read_alerts(self.alerts_dir)
        except OSError as error:
            return HostStatus(
                checked_at=now,
                vault=vault,
                vault_error=vault_error,
                alerts_installed=True,
                alerts=(),
                unreadable_alerts=0,
                alerts_error=_text(error),
            )
        return HostStatus(
            checked_at=now,
            vault=vault,
            vault_error=vault_error,
            alerts_installed=reading.installed,
            alerts=reading.alerts,
            unreadable_alerts=reading.unreadable,
        )


def _text(error: BaseException) -> str:
    text = f"{type(error).__name__}: {error}"
    return text if len(text) <= 500 else text[:497] + "..."


HOST_STATUS_SCHEMA_MODELS: Final = {"api-v1-host-status": HostStatus}
