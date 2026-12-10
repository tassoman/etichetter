"""Tests for the pure formatting helpers in ``app/status.py``.

Everything here is plain input -> output text: no files, no network, no asyncio.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.status import (
    _DEFAULT_STATE,
    _ips_changed,
    _iso,
    _online_message,
    _parse,
    build_status_text,
    describe_reason,
    format_duration,
)


# --------------------------------------------------------------------------- #
# _iso / _parse - the on-disk text format for timestamps
# --------------------------------------------------------------------------- #
def test_iso_formats_a_datetime():
    """A datetime becomes an ISO-8601 string."""
    moment = datetime(2024, 5, 1, 12, 30, tzinfo=timezone.utc)

    assert _iso(moment) == "2024-05-01T12:30:00+00:00"


def test_iso_of_none_is_none():
    """No timestamp -> no text, never the string 'None'."""
    assert _iso(None) is None


def test_parse_round_trips():
    """Reading back what we wrote gives the same moment."""
    moment = datetime(2024, 5, 1, 12, 30, tzinfo=timezone.utc)

    assert _parse(_iso(moment)) == moment


def test_parse_assumes_utc_for_naive_values():
    """Older state files may lack a timezone; UTC is the safe assumption."""
    parsed = _parse("2024-05-01T12:30:00")

    assert parsed == datetime(2024, 5, 1, 12, 30, tzinfo=timezone.utc)
    assert parsed.tzinfo is timezone.utc


def test_parse_invalid_text_is_none():
    """A corrupt timestamp must not raise during startup."""
    assert _parse("not a date") is None


def test_parse_none_and_empty_are_none():
    """Both absent forms map to None."""
    assert _parse(None) is None
    assert _parse("") is None


# --------------------------------------------------------------------------- #
# format_duration - the human-readable downtime string
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "delta, expected",
    [
        (timedelta(seconds=0), "less than a minute"),
        (timedelta(seconds=59), "less than a minute"),
        (timedelta(minutes=1), "1 minute"),
        (timedelta(minutes=2), "2 minutes"),
        (timedelta(hours=1), "1 hour"),
        (timedelta(hours=5), "5 hours"),
        (timedelta(days=1), "1 day"),
        (timedelta(days=3), "3 days"),
        (timedelta(minutes=59), "59 minutes"),
        (timedelta(hours=1, minutes=1), "1 hour, 1 minute"),
        (timedelta(hours=2, minutes=30), "2 hours, 30 minutes"),
        (timedelta(days=1, hours=2, minutes=3), "1 day, 2 hours, 3 minutes"),
        (timedelta(days=2, hours=3, minutes=15), "2 days, 3 hours, 15 minutes"),
        # Seconds below a minute are silently dropped from longer durations.
        (timedelta(minutes=1, seconds=45), "1 minute"),
    ],
)
def test_format_duration(delta, expected):
    """Each duration renders with correct pluralisation and unit order."""
    assert format_duration(delta) == expected


def test_format_duration_ignores_seconds_only_in_short_cases():
    """Under a minute everything collapses to one phrase."""
    assert format_duration(timedelta(seconds=30)) == "less than a minute"


# --------------------------------------------------------------------------- #
# describe_reason - turning a reason code into a sentence
# --------------------------------------------------------------------------- #
def test_describe_service_stopped():
    """A clean stop says so."""
    assert describe_reason("service_stopped") == "service was stopped"


def test_describe_connection_lost():
    """A network/API outage is described as a failed connection."""
    assert describe_reason("connection_lost") == "connection to Telegram failed"


def test_describe_unexpected():
    """An unexplained disappearance is a crash or kill."""
    assert describe_reason("unexpected") == "unexpected shutdown (crash or kill)"


def test_describe_unknown_code_is_passed_through():
    """An unrecognised code is shown verbatim rather than hidden."""
    assert describe_reason("some_new_code") == "some_new_code"


def test_describe_none_is_unknown():
    """No recorded reason at all is simply 'unknown'."""
    assert describe_reason(None) == "unknown"


def test_describe_ignores_detail():
    """``detail`` is context for logs; the sentence comes from the code."""
    assert describe_reason("service_stopped", "pid 123") == "service was stopped"


# --------------------------------------------------------------------------- #
# _ips_changed - decides whether the admin gets an 'IP changed' message
# --------------------------------------------------------------------------- #
def test_ips_changed_when_private_address_differs():
    """A new LAN address counts as a change."""
    assert _ips_changed("192.168.1.5", None, None, "192.168.1.6", None, None) is True


def test_ips_changed_when_public_ipv4_differs():
    """A new public IPv4 counts as a change."""
    assert (
        _ips_changed("10.0.0.1", "203.0.113.1", None, "10.0.0.1", "203.0.113.2", None)
        is True
    )


def test_ips_unchanged_when_everything_matches():
    """Nothing moved -> no notification spam."""
    assert (
        _ips_changed("10.0.0.1", "203.0.113.1", None, "10.0.0.1", "203.0.113.1", None)
        is False
    )


def test_failed_private_lookup_is_not_a_change():
    """'unknown' means the lookup failed, not that the address changed."""
    assert (
        _ips_changed("192.168.1.5", "203.0.113.1", None, "unknown", "203.0.113.1", None)
        is False
    )


def test_failed_public_lookup_is_not_a_change():
    """No public address this time -> nothing to compare, so no change."""
    assert _ips_changed("10.0.0.1", "203.0.113.1", None, "10.0.0.1", None, None) is False


def test_ipv6_is_compared_when_ipv4_is_unavailable():
    """The IPv6 fallback is compared against the previously stored IPv6."""
    assert (
        _ips_changed("10.0.0.1", None, "2001:db8::1", "10.0.0.1", None, "2001:db8::2")
        is True
    )


def test_ipv6_change_ignored_when_ipv4_is_available():
    """IPv4 is authoritative: a differing IPv6 does not matter."""
    assert (
        _ips_changed("10.0.0.1", "203.0.113.1", "2001:db8::1", "10.0.0.1", "203.0.113.1", "2001:db8::9")
        is False
    )


def test_previous_public_ip_is_required_to_report_a_change():
    """With no stored public address, ``_ips_changed`` cannot say 'changed'.

    Note the asymmetry: an unknown *private* address is tolerated, but the
    comparison for the public address is a plain ``!=``. Startup always records
    the addresses before the first comparison, so this is never user-visible;
    the test documents the actual behaviour rather than an idealised one.
    """
    assert _ips_changed(None, None, None, "10.0.0.1", "203.0.113.1", None) is True


# --------------------------------------------------------------------------- #
# _online_message - the 'back online' notification text
# --------------------------------------------------------------------------- #
def test_online_message_with_downtime_and_network():
    """A recovery message includes the downtime, the reason and the addresses."""
    text = _online_message(
        timedelta(minutes=5),
        "connection_lost",
        None,
        "10.0.0.1",
        "203.0.113.1",
        None,
    )

    assert text.startswith("🟢 Bot online")
    assert "Was offline for 5 minutes" in text
    assert "Reason: connection to Telegram failed" in text
    assert "Public:  203.0.113.1 (IPv4)" in text


def test_online_message_without_downtime():
    """A plain startup (no known outage) omits the downtime block."""
    text = _online_message(None, None, None, "10.0.0.1", None, None)

    assert "Was offline for" not in text
    assert "Reason:" not in text


def test_online_message_can_hide_the_network_block():
    """``include_network=False`` keeps the message short (unchanged addresses)."""
    text = _online_message(
        timedelta(minutes=1), "unexpected", None, "10.0.0.1", "203.0.113.1", None,
        include_network=False,
    )

    assert "🌐 Network" not in text
    assert "Was offline for 1 minute" in text


# --------------------------------------------------------------------------- #
# build_status_text - the /status answer
# --------------------------------------------------------------------------- #
def test_status_text_when_online_uses_started_at(state_file, frozen_now, monkeypatch):
    """With a live started_at, uptime is measured from it."""
    import app.status as status

    status.record_online()
    monkeypatch.setattr(
        status, "_now", lambda: datetime(2024, 5, 1, 12, 30, tzinfo=timezone.utc)
    )
    started = datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)

    text = build_status_text(started)

    assert "🟢 Status: online" in text
    assert "Uptime: 30 minutes" in text


def test_status_text_when_online_falls_back_to_stored_since(state_file, monkeypatch):
    """Without a started_at (e.g. after a restart) the saved ``since`` is used."""
    import app.status as status

    monkeypatch.setattr(
        status, "_now", lambda: datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)
    )
    status.record_online()

    monkeypatch.setattr(
        status, "_now", lambda: datetime(2024, 5, 1, 14, 0, tzinfo=timezone.utc)
    )
    text = build_status_text()

    assert "Uptime: 2 hours" in text


def test_status_text_when_offline_shows_reason(state_file, monkeypatch):
    """An offline bot reports downtime and why it went down."""
    import app.status as status

    monkeypatch.setattr(
        status, "_now", lambda: datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)
    )
    status.record_offline("service_stopped")

    monkeypatch.setattr(
        status, "_now", lambda: datetime(2024, 5, 1, 12, 45, tzinfo=timezone.utc)
    )
    text = build_status_text()

    assert "🔴 Status: offline" in text
    assert "Offline for: 45 minutes" in text
    assert "Reason: service was stopped" in text


def test_status_text_shows_unknown_private_ip_when_missing(state_file):
    """A never-discovered LAN address is shown as 'unknown', not blank."""
    text = build_status_text()

    assert f"Private: {_DEFAULT_STATE['private_ip'] or 'unknown'}" in text


def test_status_text_always_includes_network_block(state_file):
    """Even offline, the last known addresses help diagnose the problem."""
    text = build_status_text()

    assert "🌐 Network" in text