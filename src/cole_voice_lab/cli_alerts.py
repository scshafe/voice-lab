"""CLI commands of the PC's host-unit alerts: ``alerts record|clear|show`` (``host_alerts``).

@canonical cli_alerts -- registered into ``voice-lab``'s parser by ``cli.build_parser``.
``alerts record`` is what ``voice-lab-alert.service`` runs when a unit that names it in
``OnFailure=`` fails: it reads systemd's ``MONITOR_*`` variables. ``alerts clear --unit`` is a
unit's own ``ExecStartPost=``: its success removes its record. ``alerts show`` prints what the
directory holds, as ``GET /api/v1/status`` does.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .host_alerts import (
    DEFAULT_ALERTS_DIR,
    AlertError,
    alert_from_environment,
    clear_alert,
    read_alerts,
    record_alert,
)
from .models import utc_now


def _directory(options: argparse.Namespace) -> Path:
    return Path(options.alerts_dir)


def _record(options: argparse.Namespace) -> int:
    try:
        alert = alert_from_environment(os.environ, unit=options.unit, now=utc_now())
    except AlertError as error:
        print(f"voice-lab: {error}", file=sys.stderr)
        return 2
    path = record_alert(_directory(options), alert)
    print(f"recorded: {alert.unit} {alert.result} at {alert.failed_at.isoformat()} ({path})")
    return 0


def _clear(options: argparse.Namespace) -> int:
    try:
        removed = clear_alert(_directory(options), options.unit)
    except AlertError as error:
        print(f"voice-lab: {error}", file=sys.stderr)
        return 2
    print(f"cleared: {options.unit}" if removed else f"no alert for {options.unit}")
    return 0


def _show(options: argparse.Namespace) -> int:
    reading = read_alerts(_directory(options))
    if options.json:
        document = {
            "installed": reading.installed,
            "alerts": [
                alert.model_dump(mode="json", exclude_none=True) for alert in reading.alerts
            ],
            "unreadable": reading.unreadable,
        }
        print(json.dumps(document, indent=2, sort_keys=True))
        return 0
    if not reading.installed:
        print(f"no alerts directory at {options.alerts_dir} (the alert units are not installed)")
    for alert in reading.alerts:
        detail = " ".join(part for part in (alert.exit_code, alert.exit_status) if part)
        print(
            f"{alert.unit}: {alert.result}{f' ({detail})' if detail else ''} at "
            f"{alert.failed_at.isoformat()}"
            + (f", invocation {alert.invocation_id}" if alert.invocation_id else "")
        )
    if reading.unreadable:
        print(f"{reading.unreadable} record(s) could not be read")
    if reading.installed and not reading.alerts and not reading.unreadable:
        print("no unit has failed since its last success")
    return 0


def register(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``alerts`` and its three commands to ``voice-lab``'s parser."""
    alerts = commands.add_parser(
        "alerts", help="the PC's host-unit failures, recorded for the owner (host_alerts)"
    )
    alert_commands = alerts.add_subparsers(dest="alerts_command", required=True)

    def directory(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
        parser.add_argument(
            "--alerts-dir",
            default=str(DEFAULT_ALERTS_DIR),
            help=f"the alerts directory (default {DEFAULT_ALERTS_DIR})",
        )
        return parser

    record = directory(
        alert_commands.add_parser(
            "record", help="record a failed unit from systemd's MONITOR_* variables (OnFailure=)"
        )
    )
    record.add_argument("--unit", help="the failed unit (default: $MONITOR_UNIT)")
    record.set_defaults(handler=_record)
    clear = directory(
        alert_commands.add_parser("clear", help="remove a unit's record (its ExecStartPost=)")
    )
    clear.add_argument("--unit", required=True)
    clear.set_defaults(handler=_clear)
    show = directory(alert_commands.add_parser("show", help="the units whose last run failed"))
    show.add_argument("--json", action="store_true")
    show.set_defaults(handler=_show)
