"""Tests for ``_check_ip_change`` in ``app/status.py``.

This is the function that decides whether the admin gets an "IP address
changed" message. ``collect_ips`` (network) and ``_notify`` (Telegram) are both
replaced with fakes, so the tests are instant and never touch the internet.
"""

from unittest.mock import AsyncMock

import pytest

import app.status as status
from app.status import _check_ip_change


@pytest.fixture
def app():
    """A stand-in for the PTB application object.

    ``_check_ip_change`` only ever calls ``_notify``, which is patched in these
    tests, so an empty object is enough.
    """
    return object()


@pytest.fixture
def notify(monkeypatch):
    """Replace the Telegram notifier with a recording async fake."""
    fake = AsyncMock(return_value=True)
    monkeypatch.setattr(status, "_notify", fake)
    return fake


def patch_ips(monkeypatch, private="10.0.0.1", ipv4=None, ipv6=None):
    """Make ``collect_ips()`` return the given addresses."""
    monkeypatch.setattr(
        status, "collect_ips", AsyncMock(return_value=(private, ipv4, ipv6))
    )


# --------------------------------------------------------------------------- #
# No change -> stay quiet
# --------------------------------------------------------------------------- #
async def test_no_notification_when_nothing_changed(state_file, app, notify, monkeypatch):
    """Identical addresses must never produce a message."""
    status.record_online(private_ip="10.0.0.1", public_ipv4="203.0.113.1")
    patch_ips(monkeypatch, "10.0.0.1", "203.0.113.1")

    await _check_ip_change(app)

    notify.assert_not_called()


async def test_no_notification_on_first_run(state_file, app, notify, monkeypatch):
    """Nothing stored yet -> no 'old' address, so nothing to compare."""
    patch_ips(monkeypatch, "10.0.0.1", "203.0.113.1")

    await _check_ip_change(app)

    notify.assert_not_called()


# --------------------------------------------------------------------------- #
# Real changes -> notify once
# --------------------------------------------------------------------------- #
async def test_notifies_when_private_ip_changes(state_file, app, notify, monkeypatch):
    """A new LAN address is worth telling the admin about."""
    status.record_online(private_ip="10.0.0.1", public_ipv4="203.0.113.1")
    patch_ips(monkeypatch, "10.0.0.99", "203.0.113.1")

    await _check_ip_change(app)

    notify.assert_awaited_once()
    message = notify.call_args.args[1]
    assert "IP address changed" in message
    assert "10.0.0.99" in message


async def test_notifies_when_public_ipv4_changes(state_file, app, notify, monkeypatch):
    """A new public IPv4 means the ISP moved us."""
    status.record_online(private_ip="10.0.0.1", public_ipv4="203.0.113.1")
    patch_ips(monkeypatch, "10.0.0.1", "198.51.100.7")

    await _check_ip_change(app)

    notify.assert_awaited_once()
    assert "198.51.100.7" in notify.call_args.args[1]


async def test_notifies_when_ipv6_changes_and_ipv4_is_down(
    state_file, app, notify, monkeypatch
):
    """With no IPv4, the IPv6 fallback is what gets compared."""
    status.record_online(private_ip="10.0.0.1", public_ipv6="2001:db8::1")
    patch_ips(monkeypatch, "10.0.0.1", None, "2001:db8::2")

    await _check_ip_change(app)

    notify.assert_awaited_once()
    assert "2001:db8::2" in notify.call_args.args[1]


# --------------------------------------------------------------------------- #
# False alarms that must be suppressed
# --------------------------------------------------------------------------- #
async def test_skips_entirely_when_no_public_address(state_file, app, notify, monkeypatch):
    """Both public lookups failed -> do not even update the state file."""
    status.record_online(private_ip="10.0.0.1", public_ipv4="203.0.113.1")
    before = state_file.read_text(encoding="utf-8")

    patch_ips(monkeypatch, "10.0.0.1", None, None)
    await _check_ip_change(app)

    notify.assert_not_called()
    assert state_file.read_text(encoding="utf-8") == before


async def test_failed_private_lookup_keeps_previous_value(state_file, app, notify, monkeypatch):
    """'unknown' must not be stored over a good address, nor trigger a message."""
    status.record_online(private_ip="10.0.0.1", public_ipv4="203.0.113.1")
    patch_ips(monkeypatch, "unknown", "203.0.113.1")

    await _check_ip_change(app)

    notify.assert_not_called()
    assert status.load_state()["private_ip"] == "10.0.0.1"


async def test_ipv4_flap_does_not_alert_when_ipv6_differs(
    state_file, app, notify, monkeypatch
):
    """An IPv6 address is only meaningful as a fallback: IPv4 present -> ignore."""
    status.record_online(private_ip="10.0.0.1", public_ipv4="203.0.113.1")
    patch_ips(monkeypatch, "10.0.0.1", "203.0.113.1", "2001:db8::9")

    await _check_ip_change(app)

    notify.assert_not_called()


# --------------------------------------------------------------------------- #
# State bookkeeping
# --------------------------------------------------------------------------- #
async def test_state_is_updated_even_without_an_alert(state_file, app, notify, monkeypatch):
    """The newest addresses are always persisted, so the next check is accurate."""
    status.record_online(private_ip="10.0.0.1", public_ipv4="203.0.113.1")
    patch_ips(monkeypatch, "10.0.0.1", "203.0.113.1")

    await _check_ip_change(app)

    # Nothing changed, so no message...
    notify.assert_not_called()
    # ...but a later change is still detected because state was refreshed.
    patch_ips(monkeypatch, "10.0.0.1", "198.51.100.7")
    await _check_ip_change(app)
    notify.assert_awaited_once()


async def test_ipv4_result_clears_stored_ipv6(state_file, app, notify, monkeypatch):
    """When IPv4 comes back, the IPv6 fallback is dropped from the state."""
    status.record_online(private_ip="10.0.0.1", public_ipv6="2001:db8::1")
    patch_ips(monkeypatch, "10.0.0.1", "203.0.113.1")

    await _check_ip_change(app)

    state = status.load_state()
    assert state["public_ipv4"] == "203.0.113.1"
    assert state["public_ipv6"] is None


async def test_ipv6_is_stored_when_ipv4_is_unavailable(
    state_file, app, notify, monkeypatch
):
    """The fallback address is remembered for the next comparison."""
    status.record_online(private_ip="10.0.0.1", public_ipv4="203.0.113.1")
    patch_ips(monkeypatch, "10.0.0.1", None, "2001:db8::1")

    await _check_ip_change(app)

    assert status.load_state()["public_ipv6"] == "2001:db8::1"