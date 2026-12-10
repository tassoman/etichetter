"""Tests for ``app/alerts.py``.

Only ``find_audio_file`` is exercised: it is plain file lookup logic.
Uploading to Telegram (``send_printer_alert``) is left alone on purpose.
"""

import app.alerts as alerts
from app.alerts import find_audio_file


def test_finds_ogg_file(audio_dir):
    """An existing ``.ogg`` file is returned directly."""
    target = audio_dir / "no_paper.ogg"
    target.write_bytes(b"fake audio")

    assert find_audio_file("no_paper") == target


def test_finds_mp3_file(audio_dir):
    """``.mp3`` works too, for people who record their own alerts."""
    target = audio_dir / "cover_open.mp3"
    target.write_bytes(b"fake audio")

    assert find_audio_file("cover_open") == target


def test_prefers_ogg_over_mp3(audio_dir):
    """When both formats exist, ``.ogg`` wins (it is the Telegram voice format)."""
    ogg = audio_dir / "wrong_label.ogg"
    mp3 = audio_dir / "wrong_label.mp3"
    ogg.write_bytes(b"ogg")
    mp3.write_bytes(b"mp3")

    assert find_audio_file("wrong_label") == ogg


def test_falls_back_to_generic_print_error(audio_dir):
    """An unknown alert key still plays the generic 'print_error' file."""
    generic = audio_dir / "print_error.ogg"
    generic.write_bytes(b"generic")

    assert find_audio_file("this_key_does_not_exist") == generic


def test_returns_none_when_nothing_matches(audio_dir):
    """With an empty folder there is nothing to play."""
    assert find_audio_file("no_paper") is None


def test_directories_are_not_returned(audio_dir):
    """A folder named like an alert file must not be sent as audio."""
    (audio_dir / "no_paper.ogg").mkdir()

    assert find_audio_file("no_paper") is None


def test_reads_the_module_level_audio_dir(audio_dir):
    """Sanity check: the fixture really is what the module sees."""
    assert alerts.AUDIO_DIR == audio_dir