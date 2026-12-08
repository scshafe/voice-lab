"""The PC's host-unit alerts (review #155, Q2): ``host_alerts``, ``alerts record|clear|show``,
the vault staleness thresholds (``vault_health``) and ``GET /api/v1/status``.

Everything runs on temporary directories; no unit is started and no vault is asked.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from cole_voice_lab import vault_health
from cole_voice_lab.api.contracts import HostStatus
from cole_voice_lab.api.routing import RouteRefusal, RouteRequest
from cole_voice_lab.api.status_routes import STATUS_PATH, StatusRoutes
from cole_voice_lab.cli import main
from cole_voice_lab.host_alerts import (
    MAX_ALERTS,
    AlertError,
    HostAlert,
    alert_from_environment,
    clear_alert,
    read_alerts,
    record_alert,
)
from cole_voice_lab.library_generations import DestinationFreshness
from cole_voice_lab.paths import AssetLayout

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
LAPTOP = "voice-lab-vault-laptop.service"
INVOCATION = "0123456789abcdef0123456789abcdef"
MONITOR = {
    "MONITOR_UNIT": LAPTOP,
    "MONITOR_SERVICE_RESULT": "exit-code",
    "MONITOR_EXIT_CODE": "exited",
    "MONITOR_EXIT_STATUS": "2",
    "MONITOR_INVOCATION_ID": INVOCATION,
}


@pytest.fixture
def alerts(tmp_path: Path) -> Path:
    directory = tmp_path / "alerts"
    directory.mkdir(mode=0o700)
    return directory


def _request(method: str = "GET", scope: Any = "full", path: str = STATUS_PATH) -> RouteRequest:
    return RouteRequest(
        method=method,
        path=path,
        query="",
        header=lambda _name: None,
        content_length=None,
        read_body=lambda _limit: b"",
        scope=scope,
    )


# -- records ----------------------------------------------------------------------------------


def test_a_failure_is_recorded_from_systemds_variables_and_cleared_by_a_success(
    alerts: Path,
) -> None:
    alert = alert_from_environment(MONITOR, unit=None, now=NOW)
    assert (alert.unit, alert.result, alert.exit_code, alert.exit_status) == (
        LAPTOP,
        "exit-code",
        "exited",
        "2",
    )
    path = record_alert(alerts, alert)
    assert path == alerts / f"{LAPTOP}.json"
    assert path.stat().st_mode & 0o777 == 0o600
    assert [entry.name for entry in alerts.iterdir()] == [path.name]  # no temporary left
    reading = read_alerts(alerts)
    assert (reading.installed, reading.alerts, reading.unreadable) == (True, (alert,), 0)
    assert clear_alert(alerts, LAPTOP) is True
    assert clear_alert(alerts, LAPTOP) is False
    assert read_alerts(alerts).alerts == ()


def test_a_newer_failure_replaces_the_units_record(alerts: Path) -> None:
    record_alert(alerts, alert_from_environment(MONITOR, unit=None, now=NOW))
    later = alert_from_environment(
        {"MONITOR_SERVICE_RESULT": "timeout"}, unit=LAPTOP, now=NOW + timedelta(days=1)
    )
    record_alert(alerts, later)
    assert read_alerts(alerts).alerts == (later,)
    assert later.invocation_id is None and later.exit_code is None


def test_alerts_are_listed_oldest_first(alerts: Path) -> None:
    air = alert_from_environment(MONITOR, unit="voice-lab-vault-air.service", now=NOW)
    laptop = alert_from_environment(MONITOR, unit=LAPTOP, now=NOW - timedelta(hours=1))
    record_alert(alerts, air)
    record_alert(alerts, laptop)
    assert read_alerts(alerts).alerts == (laptop, air)


@pytest.mark.parametrize(
    "unit",
    [None, "", "sshd.service", "voice-lab-vault-laptop.timer", "../voice-lab-x.service"],
)
def test_only_voice_labs_own_services_are_recorded(unit: str | None) -> None:
    with pytest.raises(AlertError):
        alert_from_environment({}, unit=unit, now=NOW)


def test_a_malformed_variable_is_refused() -> None:
    with pytest.raises(AlertError, match="malformed"):
        alert_from_environment({**MONITOR, "MONITOR_INVOCATION_ID": "not-hex"}, unit=None, now=NOW)


def test_clearing_refuses_another_units_name(alerts: Path) -> None:
    with pytest.raises(AlertError):
        clear_alert(alerts, "../../etc/passwd")


def test_nothing_to_clear_never_touches_the_directory(tmp_path: Path) -> None:
    """A copier without the alerts directory sees it read-only, where even removing an absent
    file fails (EROFS): clearing looks first, so a missing record is never removed."""
    missing = tmp_path / "absent"
    assert clear_alert(missing, LAPTOP) is False
    read_only = tmp_path / "read-only"
    read_only.mkdir()
    read_only.chmod(0o500)
    try:
        assert clear_alert(read_only, LAPTOP) is False
    finally:
        read_only.chmod(0o700)


def test_a_missing_directory_means_not_installed(tmp_path: Path) -> None:
    reading = read_alerts(tmp_path / "absent")
    assert (reading.installed, reading.alerts, reading.unreadable) == (False, (), 0)


def test_unreadable_records_are_counted_not_hidden(alerts: Path) -> None:
    (alerts / "voice-lab-x.service.json").write_text("{not json")
    record = alert_from_environment(MONITOR, unit=LAPTOP, now=NOW)
    # A record under another unit's name is not that unit's.
    (alerts / "voice-lab-other.service.json").write_text(record.model_dump_json())
    (alerts / "voice-lab-big.service.json").write_bytes(b" " * 5000)
    os.symlink(alerts / "voice-lab-x.service.json", alerts / "voice-lab-link.service.json")
    (alerts / ".voice-lab-tmp.service.json").write_text("{}")  # a temporary: not listed
    (alerts / "README").write_text("not a record")
    reading = read_alerts(alerts)
    assert (reading.alerts, reading.unreadable) == ((), 4)


def test_a_directory_that_grew_is_read_up_to_its_bound(alerts: Path) -> None:
    for index in range(MAX_ALERTS + 3):
        unit = f"voice-lab-unit-{index:03d}.service"
        record_alert(alerts, alert_from_environment(MONITOR, unit=unit, now=NOW))
    reading = read_alerts(alerts)
    assert (len(reading.alerts), reading.unreadable) == (MAX_ALERTS, 3)


# -- the commands ------------------------------------------------------------------------------


def test_record_reads_monitor_variables(
    alerts: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    for name, value in MONITOR.items():
        monkeypatch.setenv(name, value)
    assert main(["alerts", "record", "--alerts-dir", str(alerts)]) == 0
    assert capsys.readouterr().out.startswith(f"recorded: {LAPTOP} exit-code at ")
    assert main(["alerts", "show", "--alerts-dir", str(alerts)]) == 0
    line = capsys.readouterr().out
    assert line.startswith(f"{LAPTOP}: exit-code (exited 2) at ")
    assert line.rstrip().endswith(f"invocation {INVOCATION}")
    assert main(["alerts", "show", "--alerts-dir", str(alerts), "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert (shown["installed"], shown["unreadable"]) == (True, 0)
    assert shown["alerts"][0]["unit"] == LAPTOP
    assert main(["alerts", "clear", "--alerts-dir", str(alerts), "--unit", LAPTOP]) == 0
    assert capsys.readouterr().out == f"cleared: {LAPTOP}\n"
    assert main(["alerts", "clear", "--alerts-dir", str(alerts), "--unit", LAPTOP]) == 0
    assert capsys.readouterr().out == f"no alert for {LAPTOP}\n"
    assert main(["alerts", "show", "--alerts-dir", str(alerts)]) == 0
    assert capsys.readouterr().out == "no unit has failed since its last success\n"


def test_record_without_a_unit_and_clear_of_another_name_fail(
    alerts: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.delenv("MONITOR_UNIT", raising=False)
    assert main(["alerts", "record", "--alerts-dir", str(alerts)]) == 2
    assert "not one of voice-lab's services" in capsys.readouterr().err
    assert main(["alerts", "clear", "--alerts-dir", str(alerts), "--unit", "sshd.service"]) == 2
    assert list(alerts.iterdir()) == []


def test_show_says_when_the_units_are_not_installed(tmp_path: Path, capsys: Any) -> None:
    (tmp_path / "alerts").mkdir()
    (tmp_path / "alerts" / "voice-lab-x.service.json").write_text("{}")
    assert main(["alerts", "show", "--alerts-dir", str(tmp_path / "alerts")]) == 0
    assert capsys.readouterr().out == "1 record(s) could not be read\n"
    assert main(["alerts", "show", "--alerts-dir", str(tmp_path / "absent")]) == 0
    assert "the alert units are not installed" in capsys.readouterr().out


# -- vault staleness ---------------------------------------------------------------------------


def _bound(monkeypatch: pytest.MonkeyPatch, ages: dict[str, timedelta | None]) -> None:
    """A library bound to ``ages``' destinations, each last found current that long ago."""
    monkeypatch.setattr(
        vault_health,
        "read_library_identity",
        lambda _layout: SimpleNamespace(library_id="lib-20261006-0123456789ab"),
    )
    monkeypatch.setattr(vault_health, "vault_destinations", lambda _layout: tuple(ages))

    def freshness(_layout: object, _library: str, destination: str) -> DestinationFreshness:
        age = ages[destination]
        if age is None:
            return DestinationFreshness(destination, 0, None, None, None, None)
        current = NOW - age
        return DestinationFreshness(destination, 3, "a" * 64, current, current, None)

    monkeypatch.setattr(vault_health, "read_freshness", freshness)


def test_the_laptop_is_stale_after_thirty_six_hours(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = AssetLayout.initialize(tmp_path / "lab")
    _bound(monkeypatch, {"laptop": timedelta(hours=30), "air": timedelta(days=3)})
    fresh = vault_health.vault_staleness(layout, now=NOW)
    assert (fresh.ok, fresh.stale) == (True, ())
    assert [row.stale_after_seconds for row in fresh.destinations] == [36 * 3600, 14 * 86_400]
    _bound(monkeypatch, {"laptop": timedelta(hours=37), "usb": None})
    stale = vault_health.vault_staleness(layout, now=NOW)
    assert (stale.ok, stale.stale) == (False, ("laptop",))
    # A destination without a threshold is listed, never flagged.
    assert stale.destinations[1].stale is None and stale.destinations[1].age_seconds is None
    relaxed = vault_health.vault_staleness(
        layout, now=NOW, stale_after={"laptop": timedelta(days=2)}
    )
    assert relaxed.ok


# -- GET /api/v1/status -------------------------------------------------------------------------


def test_status_answers_the_vault_and_the_alerts(
    tmp_path: Path, alerts: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = AssetLayout.initialize(tmp_path / "lab")
    _bound(monkeypatch, {"laptop": timedelta(hours=40)})
    alert = alert_from_environment(MONITOR, unit=None, now=NOW - timedelta(hours=2))
    record_alert(alerts, alert)
    routes = StatusRoutes(layout, alerts, clock=lambda: NOW)
    response = routes(_request())
    assert response is not None and (response.status, response.route) == (200, "status")
    status = HostStatus.model_validate_json(response.body)
    assert status.vault is not None and status.vault.stale == ("laptop",)
    assert (status.alerts_installed, status.alerts, status.unreadable_alerts) == (
        True,
        (alert,),
        0,
    )
    assert status.checked_at == NOW and status.vault_error is None


def test_status_of_a_pc_without_a_vault_or_alert_units(tmp_path: Path) -> None:
    layout = AssetLayout.initialize(tmp_path / "lab")
    status = StatusRoutes(layout, tmp_path / "absent", clock=lambda: NOW).status()
    assert status.vault is not None and status.vault.library_id is None and status.vault.ok
    assert (status.alerts_installed, status.alerts) == (False, ())


def test_unreadable_records_are_reported_in_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = AssetLayout.initialize(tmp_path / "lab")

    def broken(*_args: object, **_kwargs: object) -> object:
        raise ValueError("a record is not valid")

    monkeypatch.setattr("cole_voice_lab.api.status_routes.vault_staleness", broken)
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("")
    status = StatusRoutes(layout, not_a_directory, clock=lambda: NOW).status()
    assert status.vault is None and status.vault_error == "ValueError: a record is not valid"
    assert status.alerts_installed and status.alerts_error is not None
    assert status.alerts_error.startswith("NotADirectoryError")


def test_status_is_read_only_for_full_tokens(tmp_path: Path) -> None:
    routes = StatusRoutes(AssetLayout.initialize(tmp_path / "lab"), tmp_path, clock=lambda: NOW)
    assert routes(_request(path="/api/v1/other")) is None
    with pytest.raises(RouteRefusal) as refused:
        routes(_request("POST"))
    assert refused.value.status == 405
    with pytest.raises(RouteRefusal) as scoped:
        routes(_request(scope="corpus-client"))
    assert (scoped.value.status, scoped.value.code) == (403, "client_scope")
    head = routes(_request("HEAD"))
    assert head is not None and head.status == 200


def test_the_alert_contract_round_trips() -> None:
    alert = alert_from_environment(MONITOR, unit=None, now=NOW)
    assert HostAlert.model_validate_json(alert.model_dump_json()) == alert
