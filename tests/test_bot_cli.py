"""Tests for the command-line argument parsing in ``bot.py``.

Only the two pure helpers are tested: ``parse_log_level`` and ``parse_args``.
Starting the actual bot is out of scope.
"""

import argparse

import pytest

from bot import parse_args, parse_log_level


def test_valid_level_is_returned(monkeypatch):
    """A recognised level passes through unchanged."""
    assert parse_log_level("WARNING") == "WARNING"


def test_lowercase_is_normalised(monkeypatch):
    """Users may type lowercase; it must be upper-cased."""
    assert parse_log_level("debug") == "DEBUG"


def test_invalid_level_raises(monkeypatch):
    """A typo must be reported as an argparse error, not silently ignored."""
    with pytest.raises(argparse.ArgumentTypeError):
        parse_log_level("VERBOSE")


def test_default_log_level_comes_from_config(monkeypatch):
    """With no flag given, ``--log-level`` defaults to the configured LOG_LEVEL."""
    import bot

    monkeypatch.setattr(bot, "LOG_LEVEL", "ERROR")

    args = parse_args([])

    assert args.log_level == "ERROR"


def test_explicit_log_level_wins(monkeypatch):
    """An explicit flag overrides the default."""
    args = parse_args(["--log-level", "critical"])

    assert args.log_level == "CRITICAL"


def test_unknown_argument_exits(monkeypatch):
    """argparse calls sys.exit() for unknown flags; the test expects SystemExit."""
    with pytest.raises(SystemExit):
        parse_args(["--nonsense"])