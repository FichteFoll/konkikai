"""Unit tests for the persistent mpv IPC client against a fake mpv socket."""

from __future__ import annotations

import logging
import socket
import threading
import time

import pytest

from konkikai.mpv.client import OBSERVED_PROPERTIES, MpvClient, MpvEvent


def _wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


@pytest.fixture
def client(fake_mpv_client):
    return fake_mpv_client


def test_cache_follows_observed_properties(client, fake_mpv):
    assert client.connected
    assert client.socket_path == fake_mpv.path
    assert client.get("pause") is False

    fake_mpv.set_prop("pause", True)

    assert _wait_until(lambda: client.get("pause") is True)
    assert _wait_until(lambda: MpvEvent("property", "pause", True) in client.events)


def test_command_reply_is_matched_by_request_id(client, fake_mpv):
    fake_mpv.preface(
        "get_property",
        {"event": "seek"},
        {"request_id": 0, "error": "success", "data": "stray"},
    )

    reply = client.command(["get_property", "volume"])

    assert reply["error"] == "success"
    assert reply["data"] == 80.0
    assert _wait_until(lambda: any(e.kind == "event" and e.name == "seek" for e in client.events))


def test_send_does_not_wait_and_its_reply_is_dropped(client, fake_mpv):
    client.send(["show-text", "hello", 3000])

    assert _wait_until(lambda: ["show-text", "hello", 3000] in fake_mpv.commands)
    assert client.command(["get_property", "volume"])["data"] == 80.0


def test_subscriber_may_call_command(client, fake_mpv):
    done = threading.Event()
    result = {}

    def on_event(ev: MpvEvent) -> None:
        if ev.kind != "property" or ev.name != "pause" or done.is_set():
            return
        try:
            result["reply"] = client.command(["get_property", "volume"])
        except Exception as exc:
            result["reply"] = exc
        done.set()

    client.subscribe(on_event)
    fake_mpv.set_prop("pause", True)

    assert done.wait(2.0)
    assert isinstance(result["reply"], dict), result["reply"]
    assert result["reply"]["data"] == 80.0


def test_set_property_writes_through_to_cache(client, fake_mpv):
    fake_mpv.set_property_echo_delay = 0.5

    reply = client.command(["set_property", "pause", True])

    assert reply["error"] == "success"
    assert client.get("pause") is True


def test_reconnects_after_mpv_exit(client, fake_mpv):
    observes = len(OBSERVED_PROPERTIES)
    assert fake_mpv.connections == 1
    assert sum(c[0] == "observe_property" for c in fake_mpv.commands) == observes

    client.reachable.clear()
    fake_mpv.close_clients()

    assert _wait_until(lambda: MpvEvent("disconnected", None) in client.events)
    assert not client.connected
    assert client.get("pause") is None

    client.reachable.set()
    assert _wait_until(lambda: fake_mpv.connections == 2)
    assert _wait_until(lambda: client.get("path") == "/a.mkv")
    assert _wait_until(lambda: client.events.count(MpvEvent("connected", None)) == 2)
    assert sum(c[0] == "observe_property" for c in fake_mpv.commands) == 2 * observes


def test_no_reconnect_right_after_disconnect(client, fake_mpv):
    fake_mpv.close_clients()

    assert _wait_until(lambda: MpvEvent("disconnected", None) in client.events)
    with pytest.raises(FileNotFoundError):
        client.command(["get_property", "volume"], timeout=0.2)
    assert fake_mpv.connections == 1
    assert _wait_until(lambda: fake_mpv.connections == 2)


def test_failed_connect_holds_off_all_callers(tmp_path, caplog):
    path = tmp_path / "dead.sock"
    # Bound but not listening, so connecting to it fails with ECONNREFUSED.
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        dead.bind(str(path))
        client = MpvClient(lambda: str(path))

        with caplog.at_level(logging.DEBUG, logger="konkikai.mpv.client"):
            first = client.ensure_connected(0.2)
            second = client.ensure_connected(0.2)
    finally:
        dead.close()

    assert first is False
    assert second is False
    assert sum("connect to" in r.getMessage() for r in caplog.records) == 1


def test_connection_reset_is_a_normal_close(caplog):
    class ResettingSocket:
        closed = False

        def recv(self, _size):
            raise ConnectionResetError(104, "Connection reset by peer")

        def close(self):
            self.closed = True

    client = MpvClient(lambda: None)
    stub = ResettingSocket()

    with caplog.at_level(logging.DEBUG, logger="konkikai.mpv.client"):
        client._read_until_closed(stub)

    assert not any("read failed" in r.getMessage() for r in caplog.records)
    assert stub.closed
    assert client._events.get_nowait() == MpvEvent("disconnected", None)


def test_stop_is_final(client, fake_mpv):
    client.stop()

    assert not client.connected
    assert not client.ensure_connected(0.2)
    with pytest.raises(FileNotFoundError):
        client.command(["get_property", "pause"])
    time.sleep(0.6)  # longer than the reconnect interval
    assert fake_mpv.connections == 1


def _after(delay: float, action) -> None:
    threading.Timer(delay, action).start()


def test_wait_until_returns_on_the_property_event(client, fake_mpv):
    emitted: list[float] = []

    def emit() -> None:
        emitted.append(time.monotonic())
        fake_mpv.set_prop("path", "x.mkv")

    _after(0.2, emit)

    assert client.wait_until(lambda: client.get("path") == "x.mkv", timeout=2.0)
    assert time.monotonic() - emitted[0] < 0.08


def test_wait_until_times_out_without_a_change(client):
    started = time.monotonic()

    assert not client.wait_until(lambda: client.get("path") == "x.mkv", timeout=0.3)
    assert time.monotonic() - started >= 0.3


def test_wait_until_gives_up_when_the_connection_drops(client, fake_mpv):
    client.reachable.clear()
    _after(0.1, fake_mpv.close_clients)
    started = time.monotonic()

    assert not client.wait_until(lambda: client.get("path") == "x.mkv", timeout=5.0)
    assert time.monotonic() - started < 1.0
    assert not client.wait_until(lambda: False, timeout=5.0)
    assert time.monotonic() - started < 1.0
