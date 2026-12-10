"""Tests for the status state file in ``app/status.py``.

The state file is a small JSON document that lets the bot survive restarts and
report how long it was offline. Every test here points ``STATUS_STATE_FILE`` at
a temporary folder, so the real ``state/bot_status.json`` is never touched.
"""

import json
from datetime import datetime, timedelta, timezone

import app.status as status
from app.status import (
    _DEFAULT_STATE,
    load_state,
    record_offline,
    record_online,
    save_state,
    touch_heartbeat,
)


# --------------------------------------------------------------------------- #
# load_state
# --------------------------------------------------------------------------- #
def test_load_missing_file_returns_defaults(state_file):
    """First ever run: no file yet, so the defaults are used."""
    state = load_state()

    assert state == _DEFAULT_STATE
    assert state is not _DEFAULT_STATE  # a copy, not the shared dict


def test_load_corrupt_json_returns_defaults(state_file):
    """A half-written or hand-edited file must not crash the bot."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text("{ this is not json", encoding="utf-8")

    assert load_state() == _DEFAULT_STATE


def test_load_non_dict_json_returns_defaults(state_file):
    """Valid JSON that is not an object (e.g. a list) is also unusable."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text('["unexpected"]', encoding="utf-8")

    assert load_state() == _DEFAULT_STATE


def test_load_ignores_unknown_keys(state_file):
    """Keys we do not know about are dropped instead of polluting the state."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps({"status": "online", "legacy_key": "junk"}),
        encoding="utf-8",
    )

    state = load_state()

    assert state["status"] == "online"
    assert "legacy_key" not in state
    assert set(state) == set(_DEFAULT_STATE)


def test_load_keeps_partial_data(state_file):
    """A file with only some keys is merged onto the defaults."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps({"status": "online"}), encoding="utf-8")

    state = load_state()

    assert state["status"] == "online"
    assert state["since"] is None  # filled in from the defaults


# --------------------------------------------------------------------------- #
# save_state
# --------------------------------------------------------------------------- #
def test_save_creates_parent_directories(state_file):
    """The ``state/`` folder is created on demand."""
    assert not state_file.parent.exists()

    save_state(dict(_DEFAULT_STATE, status="online"))

    assert state_file.is_file()


def test_save_writes_readable_json(state_file):
    """What is written must be plain JSON we can load back."""
    save_state(dict(_DEFAULT_STATE, status="online", private_ip="10.0.0.9"))

    data = json.loads(state_file.read_text(encoding="utf-8"))

    assert data["status"] == "online"
    assert data["private_ip"] == "10.0.0.9"


def test_save_leaves_no_temporary_file(state_file):
    """The atomic write uses a ``.tmp`` file that must be renamed away."""
    save_state(dict(_DEFAULT_STATE))

    assert not (state_file.parent / "bot_status.tmp").exists()
    leftovers = [p for p in state_file.parent.iterdir() if p.suffix == ".tmp"]
    assert leftovers == []


def test_save_overwrites_previous_content(state_file):
    """Saving twice keeps only the latest state."""
    save_state(dict(_DEFAULT_STATE, status="online"))
    save_state(dict(_DEFAULT_STATE, status="offline", last_offline_reason="unexpected"))

    state = load_state()

    assert state["status"] == "offline"
    assert state["last_offline_reason"] == "unexpected"


def test_save_swallows_write_errors(state_file, monkeypatch):
    """A read-only disk must not crash the bot: the error is logged, not raised."""
    def boom(*_args, **_kwargs):
        raise OSError("disk is read-only")

    monkeypatch.setattr(status.os, "replace", boom)

    save_state(dict(_DEFAULT_STATE))  # must not raise


# --------------------------------------------------------------------------- #
# record_online
# --------------------------------------------------------------------------- #
def test_record_online_sets_status_and_timestamps(state_file, frozen_now):
    """Coming online stamps the transition time, the last-online time and the beat."""
    moment = frozen_now(datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc))

    state = record_online()

    assert state["status"] == "online"
    assert state["since"] == moment.isoformat()
    assert state["last_online_at"] == moment.isoformat()
    assert state["heartbeat_at"] == moment.isoformat()


def test_record_online_keeps_since_on_repeated_calls(state_file, monkeypatch):
    """``since`` marks the start of the online period and must not move."""
    first = datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)
    second = datetime(2024, 5, 1, 12, 5, tzinfo=timezone.utc)

    monkeypatch.setattr(status, "_now", lambda: first)
    record_online()

    monkeypatch.setattr(status, "_now", lambda: second)
    state = record_online()

    assert state["since"] == first.isoformat()
    assert state["last_online_at"] == second.isoformat()


def test_record_online_restarts_since_after_offline(state_file, monkeypatch):
    """Transitioning offline -> online starts a fresh online period."""
    monkeypatch.setattr(status, "_now", lambda: datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc))
    record_online()
    record_offline("service_stopped")

    later = datetime(2024, 5, 1, 13, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(status, "_now", lambda: later)
    state = record_online()

    assert state["since"] == later.isoformat()


def test_record_online_stores_private_ip(state_file):
    """A discovered LAN address is remembered for the /status report."""
    state = record_online(private_ip="192.168.1.50")

    assert state["private_ip"] == "192.168.1.50"


def test_record_online_with_ipv4_clears_stored_ipv6(state_file):
    """IPv4 is authoritative, so a stale IPv6 fallback is discarded."""
    record_online(public_ipv6="2001:db8::1")
    state = record_online(public_ipv4="203.0.113.10")

    assert state["public_ipv4"] == "203.0.113.10"
    assert state["public_ipv6"] is None


def test_record_online_with_only_ipv6_stores_ipv6(state_file):
    """When IPv4 is unavailable the fallback address is kept."""
    state = record_online(public_ipv6="2001:db8::1")

    assert state["public_ipv6"] == "2001:db8::1"
    assert state["public_ipv4"] is None


def test_record_online_keeps_previous_ip_when_lookup_fails(state_file):
    """Passing None means 'no new information', not 'erase the address'."""
    record_online(private_ip="192.168.1.50", public_ipv4="203.0.113.10")

    state = record_online(private_ip=None, public_ipv4=None, public_ipv6=None)

    assert state["private_ip"] == "192.168.1.50"
    assert state["public_ipv4"] == "203.0.113.10"


def test_record_online_persists_to_disk(state_file):
    """The change must be written, not just returned."""
    record_online(private_ip="10.1.2.3")

    assert json.loads(state_file.read_text(encoding="utf-8"))["private_ip"] == "10.1.2.3"


# --------------------------------------------------------------------------- #
# record_offline
# --------------------------------------------------------------------------- #
def test_record_offline_sets_reason_and_time(state_file, frozen_now):
    """Going offline records the reason and the moment it was noticed."""
    moment = frozen_now(datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc))

    state = record_offline("connection_lost", "timeout")

    assert state["status"] == "offline"
    assert state["since"] == moment.isoformat()
    assert state["last_offline_at"] == moment.isoformat()
    assert state["last_offline_reason"] == "connection_lost"
    assert state["last_offline_detail"] == "timeout"


def test_record_offline_uses_explicit_since(state_file, monkeypatch):
    """The heartbeat passes the first failed attempt, not the moment of giving up."""
    now = datetime(2024, 5, 1, 12, 10, tzinfo=timezone.utc)
    first_failure = datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(status, "_now", lambda: now)

    state = record_offline("connection_lost", since=first_failure)

    assert state["since"] == first_failure.isoformat()
    assert state["last_offline_at"] == now.isoformat()


def test_record_offline_is_idempotent(state_file, monkeypatch):
    """Repeated heartbeat failures must not reset the downtime clock."""
    start = datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(status, "_now", lambda: start)
    record_offline("connection_lost", "first failure")

    later = start + timedelta(minutes=5)
    monkeypatch.setattr(status, "_now", lambda: later)
    state = record_offline("connection_lost", "second failure")

    assert state["since"] == start.isoformat()
    assert state["last_offline_detail"] == "first failure"


def test_record_offline_override_reason_keeps_earliest_since(state_file, monkeypatch):
    """A graceful stop replaces the reason but keeps the true start of downtime."""
    start = datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(status, "_now", lambda: start)
    record_offline("connection_lost", "network hiccup")

    later = start + timedelta(minutes=2)
    monkeypatch.setattr(status, "_now", lambda: later)
    state = record_offline("service_stopped", override_reason=True)

    assert state["since"] == start.isoformat()
    assert state["last_offline_reason"] == "service_stopped"
    assert state["last_offline_detail"] is None


def test_record_offline_from_online_starts_now(state_file, monkeypatch):
    """An online bot going offline starts the clock immediately."""
    monkeypatch.setattr(status, "_now", lambda: datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc))
    record_online()

    crash = datetime(2024, 5, 1, 14, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(status, "_now", lambda: crash)
    state = record_offline("unexpected")

    assert state["since"] == crash.isoformat()


# --------------------------------------------------------------------------- #
# touch_heartbeat
# --------------------------------------------------------------------------- #
def test_touch_heartbeat_updates_only_the_timestamp(state_file, monkeypatch):
    """A heartbeat must not disturb the status: it only proves 'still alive'."""
    monkeypatch.setattr(status, "_now", lambda: datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc))
    record_online(private_ip="10.0.0.4")

    beat = datetime(2024, 5, 1, 12, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(status, "_now", lambda: beat)
    state = touch_heartbeat()

    assert state["heartbeat_at"] == beat.isoformat()
    assert state["status"] == "online"
    assert state["private_ip"] == "10.0.0.4"


def test_touch_heartbeat_persists(state_file):
    """The heartbeat time survives a reload, which is how crashes are detected."""
    touch_heartbeat()

    assert load_state()["heartbeat_at"] is not None