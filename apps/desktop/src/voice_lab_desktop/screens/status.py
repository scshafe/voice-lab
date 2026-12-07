"""Sign-in and status (design §6.1): the server, its gates, the job runner, the spool.

The account and the settings belong to the app model (``app.py``); this model reads what
the server says about itself: ``GET /api/v1/meta`` (build, API versions served, minimum
client version), ``GET /api/v1/summary`` (the playback, transcript-text and feature-detail
gates) and ``GET /api/v1/watch`` (the job runner's watcher), and counts the local spool
(measurement sessions and packaged prompted sessions waiting for the server's acceptance;
prompted ones held on this machine until spike S-1 passes, D-042, are counted apart).
``GET /api/v1/status`` adds the PC's own units: how old each vault copy is, and the host units
whose last run failed (review #155, Q2), with a warning when either needs the owner.
"""

from __future__ import annotations

import re
from typing import Any

from PySide6.QtCore import Signal, Slot

from cole_voice_lab.api.contracts import ApiMeta, HostStatus
from cole_voice_lab.api.journey_contracts import JourneySummary, WatchStatus

from .. import __version__
from ..api import API_VERSION
from ..measurement.store import SessionStore
from ..prompted import uploads as prompted_uploads
from ..prompted.store import PromptedStore
from ..viewmodel import AppContext, ViewModel, qproperty

type _Answers = tuple[ApiMeta, JourneySummary | None, WatchStatus | None, str, HostStatus | str]
_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


def version_tuple(text: str) -> tuple[int, int, int] | None:
    match = _VERSION.match(text)
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def client_problem(meta: ApiMeta, version: str = __version__) -> str:
    """Why this app cannot use the server ("" when it can)."""
    if API_VERSION not in meta.api_versions:
        served = ", ".join(meta.api_versions) or "none"
        return f"The server does not serve /api/{API_VERSION} (it serves {served}): update the app."
    mine, minimum = version_tuple(version), version_tuple(meta.minimum_client_version)
    if mine is not None and minimum is not None and mine < minimum:
        return (
            f"This app ({version}) is older than the server's minimum client version "
            f"({meta.minimum_client_version}): update it."
        )
    return ""


def watch_lines(watch: WatchStatus) -> list[str]:
    """The job runner's watcher, in a few plain lines."""
    if not watch.enabled:
        return [f"Not running ({watch.reason or 'no state yet'})."]
    state: dict[str, Any] = dict(watch.state or {})
    lines = []
    last = state.get("lastRun")
    if isinstance(last, dict):
        when = last.get("at") or last.get("finishedAt") or last.get("startedAt") or "?"
        what = last.get("status") or "?"
        extra = f", {last['newCount']} new" if isinstance(last.get("newCount"), int) else ""
        lines.append(f"Last run: {what} at {when}{extra}.")
    else:
        lines.append("No run recorded yet.")
    if state.get("nextDigestAt"):
        lines.append(f"Next digest: {state['nextDigestAt']}.")
    return lines


def _age(seconds: int) -> str:
    days, rest = divmod(seconds, 86_400)
    hours = rest // 3600
    if days:
        return f"{days} d {hours} h"
    return f"{hours} h" if hours else f"{rest // 60} min"


def host_lines(status: HostStatus) -> list[str]:
    """The PC's vault copies and failed units, in plain lines."""
    lines: list[str] = []
    vault = status.vault
    if vault is None:
        lines.append(f"Vault copies: their records could not be read ({status.vault_error}).")
    elif not vault.destinations:
        lines.append("Vault copies: no destination is bound on the PC.")
    for row in () if vault is None else vault.destinations:
        if row.age_seconds is None:
            text = f"Vault copy, {row.destination}: nothing copied yet"
        else:
            text = (
                f"Vault copy, {row.destination}: generation {row.generation}, "
                f"current {_age(row.age_seconds)} ago"
            )
        if row.stale and row.stale_after_seconds is not None:
            text += f" (stale: over {_age(row.stale_after_seconds)})"
        lines.append(text + ".")
    if status.alerts_error is not None:
        lines.append(f"Failed units: the alerts could not be read ({status.alerts_error}).")
    elif not status.alerts_installed:
        lines.append("Failed units: the alert units are not installed on the PC.")
    elif not status.alerts and not status.unreadable_alerts:
        lines.append("No unit has failed since its last success.")
    for alert in status.alerts:
        when = alert.failed_at.strftime("%Y-%m-%d %H:%M UTC")
        lines.append(f"{alert.unit} failed ({alert.result}) at {when}.")
    if status.unreadable_alerts:
        lines.append(f"{status.unreadable_alerts} alert record(s) could not be read.")
    return lines


def host_warning(status: HostStatus) -> str:
    """What on the PC needs the owner ("" when nothing does)."""
    problems: list[str] = []
    if status.vault is None:
        problems.append("the vault copies' records could not be read")
    else:
        problems += [f"the vault copy on {name} is stale" for name in status.vault.stale]
    if status.alerts:
        units = ", ".join(alert.unit for alert in status.alerts)
        problems.append(f"{units} failed")
    if status.alerts_error is not None or status.unreadable_alerts:
        problems.append("some alerts could not be read")
    return ("On the PC, " + "; ".join(problems) + ".") if problems else ""


class StatusModel(ViewModel):
    changed = Signal()
    spoolChanged = Signal()

    state = qproperty(str, "state", changed)  # idle | loading | loaded | failed
    error = qproperty(str, "error", changed)
    serverBuild = qproperty(str, "serverBuild", changed)
    apiVersions = qproperty(str, "apiVersions", changed)
    minimumClientVersion = qproperty(str, "minimumClientVersion", changed)
    clientProblem = qproperty(str, "clientProblem", changed)
    playbackEnabled = qproperty(bool, "playbackEnabled", changed)
    transcriptTextEnabled = qproperty(bool, "transcriptTextEnabled", changed)
    featureDetailEnabled = qproperty(bool, "featureDetailEnabled", changed)
    watchLines = qproperty("QVariantList", "watchLines", changed)
    hostLines = qproperty("QVariantList", "hostLines", changed)
    hostWarning = qproperty(str, "hostWarning", changed)
    pendingCount = qproperty(int, "pendingCount", spoolChanged)
    failedCount = qproperty(int, "failedCount", spoolChanged)
    spoolText = qproperty(str, "spoolText", spoolChanged)

    def __init__(
        self, context: AppContext, spool: SessionStore, prompted: PromptedStore | None = None
    ) -> None:
        super().__init__(
            context,
            {
                "state": "idle",
                "error": "",
                "serverBuild": "",
                "apiVersions": "",
                "minimumClientVersion": "",
                "clientProblem": "",
                "playbackEnabled": False,
                "transcriptTextEnabled": False,
                "featureDetailEnabled": False,
                "watchLines": [],
                "hostLines": [],
                "hostWarning": "",
                "pendingCount": 0,
                "failedCount": 0,
                "spoolText": "",
            },
        )
        self.spool = spool
        self.prompted = prompted

    def activate(self) -> None:
        self.refresh_spool()
        if self._v["state"] in ("idle", "failed"):
            self.refresh()

    def forget(self) -> None:
        self._set(
            self.changed,
            state="idle",
            error="",
            serverBuild="",
            apiVersions="",
            minimumClientVersion="",
            clientProblem="",
            playbackEnabled=False,
            transcriptTextEnabled=False,
            featureDetailEnabled=False,
            watchLines=[],
            hostLines=[],
            hostWarning="",
        )

    @Slot()
    def refresh(self) -> None:
        context = self.context
        if not context.config.configured or not context.session.signed_in:
            self.forget()
            return
        self._set(self.changed, state="loading", error="")

        def work() -> _Answers:
            api = context.api()
            meta = api.meta()
            try:
                summary: JourneySummary | None = api.summary()
                watch: WatchStatus | None = api.watch()
                missing = ""
            except Exception as exc:  # noqa: BLE001 - shown; meta alone still says a lot
                summary, watch, missing = None, None, str(exc)
            try:
                host: HostStatus | str = api.status()
            except Exception as exc:  # noqa: BLE001 - shown in the PC's card
                host = str(exc)
            return meta, summary, watch, missing, host

        def done(result: _Answers | None, error: BaseException | None) -> None:
            if error is not None or result is None:
                self._set(self.changed, state="failed", error=self.failure(error or ValueError()))
                return
            meta, summary, watch, missing, host = result
            self._set(
                self.changed,
                state="loaded",
                error=f"The journey routes did not answer: {missing}" if missing else "",
                serverBuild=meta.server_build,
                apiVersions=", ".join(meta.api_versions),
                minimumClientVersion=meta.minimum_client_version,
                clientProblem=client_problem(meta),
                playbackEnabled=bool(summary and summary.playback_enabled),
                transcriptTextEnabled=bool(summary and summary.transcript_text_enabled),
                featureDetailEnabled=bool(summary and summary.feature_detail_enabled),
                watchLines=watch_lines(watch) if watch is not None else [],
                hostLines=(
                    host_lines(host)
                    if isinstance(host, HostStatus)
                    else [f"The server did not answer /api/v1/status: {host}"]
                ),
                hostWarning=host_warning(host) if isinstance(host, HostStatus) else "",
            )

        context.tasks.submit(work, done)

    @Slot()
    def refresh_spool(self) -> None:
        states = [s.upload_state for s in self.spool.sessions()]
        held = 0
        if self.prompted is not None:
            prompted = [
                package.upload_state for package in prompted_uploads.packages(self.prompted)
            ]
            if not self.context.config.prompted_uploads:
                held = prompted.count("pending")
                prompted = [state for state in prompted if state != "pending"]
            states += prompted
        pending = states.count("pending")
        failed = states.count("failed")
        if not states and not held:
            text = "No local sessions."
        elif pending or failed or held:
            parts = [f"{pending} waiting for a receipt"] if pending else []
            parts += [f"{failed} refused by the server"] if failed else []
            parts += [f"{held} prompted, held here until spike S-1 passes"] if held else []
            text = "Sessions: " + "; ".join(parts) + "."
        else:
            text = "Every local session has been accepted by the server."
        self._set(self.spoolChanged, pendingCount=pending, failedCount=failed, spoolText=text)
