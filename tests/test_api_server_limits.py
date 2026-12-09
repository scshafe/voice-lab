"""The API server's own limits (review #155, Q6): a cap on the connections it answers at once,
with an immediate 503 beyond it, and an idle timeout on every read and write, as the vault
server has. A stalled client never holds a worker, and a burst never queues threads without
bound."""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from home_host_fixtures import jwks, policy

from cole_voice_lab.api import server as server_module
from cole_voice_lab.api.auth import TokenVerifier
from cole_voice_lab.api.contracts import REFUSAL_CODES, ApiMeta, ApiRefusal
from cole_voice_lab.api.server import ApiServer
from cole_voice_lab.api.staging import IntakeStaging
from cole_voice_lab.paths import AssetLayout


def _server(tmp_path: Path, *, max_connections: int) -> ApiServer:
    jwks_path = tmp_path / "jwks.json"
    jwks_path.write_text(json.dumps(jwks()), encoding="utf-8")
    return ApiServer(
        ("127.0.0.1", 0),
        staging=IntakeStaging(AssetLayout.initialize(tmp_path / "lab"), min_free_bytes=0),
        verifier=TokenVerifier(policy(jwks_path)),
        meta=ApiMeta(server_build="test-build", minimum_client_version="0.1.0"),
        log=False,
        max_connections=max_connections,
    )


@pytest.fixture
def one_slot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ApiServer]:
    monkeypatch.setattr(server_module._ApiHandler, "timeout", 1.0)
    server = _server(tmp_path, max_connections=1)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _health(port: int) -> tuple[int, bytes, str | None]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", "/healthz")
        response = connection.getresponse()
        return response.status, response.read(), response.getheader("Retry-After")
    finally:
        connection.close()


def _wait_for(predicate: object, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():  # type: ignore[operator]
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def test_a_connection_beyond_the_cap_is_refused_at_once(one_slot: ApiServer) -> None:
    port = one_slot.server_address[1]
    stalled = socket.create_connection(("127.0.0.1", port))
    try:
        stalled.sendall(b"GET /heal")  # a request line that never ends holds the one slot
        _wait_for(lambda: one_slot._slots._value == 0)  # noqa: SLF001
        started = time.monotonic()
        status, body, retry = _health(port)
        assert time.monotonic() - started < 1.0
        assert (status, retry) == (503, "1")
        refusal = ApiRefusal.model_validate_json(body)
        assert refusal.error == "server_busy" and "server_busy" in REFUSAL_CODES
    finally:
        stalled.close()


def test_a_stalled_client_is_dropped_and_its_slot_freed(one_slot: ApiServer) -> None:
    port = one_slot.server_address[1]
    stalled = socket.create_connection(("127.0.0.1", port))
    try:
        stalled.sendall(b"GET /heal")
        _wait_for(lambda: one_slot._slots._value == 0)  # noqa: SLF001
        # The idle timeout (1 s here, 60 s in service) closes it and gives the slot back.
        _wait_for(lambda: one_slot._slots._value == 1, timeout=10)  # noqa: SLF001
        assert _health(port)[0] == 200
    finally:
        stalled.close()


def test_the_defaults_bound_the_server() -> None:
    assert server_module.MAX_CONNECTIONS == 64
    assert server_module._ApiHandler.timeout == server_module.IDLE_TIMEOUT_SECONDS == 60.0  # noqa: SLF001
