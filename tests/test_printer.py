"""Tests for ``app/printer.py``.

No physical printer is involved. The hardware-facing pieces
(``check_device_available``, ``brother_ql.convert``, ``brother_ql...send``) are
replaced with stand-ins so the tests can check *our* logic only.
"""

from io import BytesIO
from unittest.mock import MagicMock

import pytest
from brother_ql.exceptions import BrotherQLError
from PIL import Image

import app.printer as printer
from app.printer import (
    PrinterAlertError,
    check_device_available,
    classify_printer_errors,
    prepare_photo_preview,
    print_png_bytes,
)


# --------------------------------------------------------------------------- #
# classify_printer_errors - turning printer status text into a friendly alert
# --------------------------------------------------------------------------- #
def test_no_media_means_no_paper():
    """The printer's 'no media' status is really 'paper roll finished'."""
    error = classify_printer_errors(["No media"])

    assert error.alert_key == "no_paper"
    assert "Paper roll finished" in error.user_message


def test_end_of_media_means_no_paper():
    """'end of media' is the same condition as 'no media'."""
    assert classify_printer_errors(["End of media"]).alert_key == "no_paper"


def test_cover_open_is_detected():
    """A cover problem has its own message."""
    error = classify_printer_errors(["Cover open"])

    assert error.alert_key == "cover_open"
    assert "cover is open" in error.user_message


def test_paper_wins_over_cover():
    """Both conditions present: paper is reported first (order matters)."""
    error = classify_printer_errors(["Cover open", "Paper jam"])

    assert error.alert_key == "no_paper"


def test_cover_wins_over_media():
    """Cover is checked before the generic 'media'/'width' wording."""
    error = classify_printer_errors(["Media problem", "Cover open"])

    assert error.alert_key == "cover_open"


def test_wrong_width_means_wrong_label():
    """'width' indicates the roll is not the expected 62mm."""
    error = classify_printer_errors(["Unsupported media width"])

    assert error.alert_key == "wrong_label"


def test_incompatible_media_means_wrong_label():
    """'incompatible' is a label-type mismatch."""
    assert classify_printer_errors(["Incompatible media"]).alert_key == "wrong_label"


def test_unknown_error_falls_back_and_quotes_the_text():
    """Unrecognised status text is passed through so the operator can read it."""
    error = classify_printer_errors(["Something odd", "code 17"])

    assert error.alert_key == "print_error"
    assert "Something odd, code 17" in error.user_message


def test_classification_is_case_insensitive():
    """Printer status text casing is not guaranteed."""
    assert classify_printer_errors(["NO MEDIA"]).alert_key == "no_paper"


# --------------------------------------------------------------------------- #
# check_device_available - only relevant for the linux_kernel backend
# --------------------------------------------------------------------------- #
def test_check_device_skipped_for_non_kernel_backend(monkeypatch):
    """A pyusb/network backend must never touch /dev paths."""
    monkeypatch.setattr(printer, "BACKEND", "pyusb")
    monkeypatch.setattr(printer, "PRINTER", "file:///nonexistent")

    # Would raise if it actually checked the path.
    check_device_available()


def test_check_device_skipped_for_usb_identifier(monkeypatch):
    """The kernel path is only checked when the identifier is a file:// path."""
    monkeypatch.setattr(printer, "BACKEND", "linux_kernel")
    monkeypatch.setattr(printer, "PRINTER", "usb://0x04f9:0x209b")

    check_device_available()


def test_check_device_raises_when_device_is_missing(monkeypatch):
    """No /dev entry means the printer is unplugged or powered off."""
    monkeypatch.setattr(printer, "BACKEND", "linux_kernel")
    monkeypatch.setattr(printer, "PRINTER", "file:///dev/does-not-exist")
    monkeypatch.setattr(printer.Path, "exists", lambda _self: False)

    with pytest.raises(PrinterAlertError) as info:
        check_device_available()

    assert info.value.alert_key == "not_connected"
    assert "not connected" in info.value.user_message


def test_check_device_raises_when_not_readable_or_writable(monkeypatch):
    """The device exists but the user lacks permission (usually the 'lp' group)."""
    monkeypatch.setattr(printer, "BACKEND", "linux_kernel")
    monkeypatch.setattr(printer, "PRINTER", "file:///dev/etichetter-fake")
    monkeypatch.setattr(printer.Path, "exists", lambda _self: True)
    monkeypatch.setattr(printer.os, "access", lambda *_args: False)

    with pytest.raises(PrinterAlertError) as info:
        check_device_available()

    assert info.value.alert_key == "not_connected"
    assert "Permission denied" in info.value.user_message


def test_check_device_passes_when_available(monkeypatch):
    """Existing and accessible -> no exception at all."""
    monkeypatch.setattr(printer, "BACKEND", "linux_kernel")
    monkeypatch.setattr(printer, "PRINTER", "file:///dev/etichetter-fake")
    monkeypatch.setattr(printer.Path, "exists", lambda _self: True)
    monkeypatch.setattr(printer.os, "access", lambda *_args: True)

    check_device_available()


# --------------------------------------------------------------------------- #
# prepare_photo_preview - pure PIL, no hardware
# --------------------------------------------------------------------------- #
def test_photo_preview_is_a_valid_png(sample_png):
    """The preview must be a real PNG image that Telegram can send."""
    result = prepare_photo_preview(sample_png)

    assert result.startswith(b"\x89PNG")
    with Image.open(BytesIO(result)) as preview:
        preview.load()
        assert preview.size == (200, 100)


def test_photo_preview_is_bilevel(sample_png):
    """The preview shows the dithered result: only pure black and pure white."""
    result = prepare_photo_preview(sample_png)

    with Image.open(BytesIO(result)) as preview:
        shades = set(preview.convert("L").getdata())

    # Dithering to 1 bit leaves no greys behind.
    assert shades <= {0, 255}


def test_photo_preview_keeps_the_original_polarity(sample_png):
    """The two inversions cancel out, so the preview looks like the input."""
    # sample_png is a black square on a white background.
    result = prepare_photo_preview(sample_png)

    with Image.open(BytesIO(result)) as preview:
        grey = preview.convert("L")
        corner = grey.getpixel((2, 2))
        centre = grey.getpixel((100, 50))

    # Background stays light, the square stays dark.
    assert corner > 128
    assert centre < 128


# --------------------------------------------------------------------------- #
# print_png_bytes - every failure mode is mapped to a helpful alert
# --------------------------------------------------------------------------- #
@pytest.fixture
def no_device_check(monkeypatch):
    """Pretend the printer device is present so we reach the send() logic."""
    monkeypatch.setattr(printer, "check_device_available", lambda: None)


@pytest.fixture
def fake_brother_ql(monkeypatch):
    """Replace the brother_ql components with recording stand-ins."""
    raster = MagicMock(name="BrotherQLRaster")
    convert = MagicMock(name="convert", return_value=["instructions"])
    send = MagicMock(name="send", return_value={"did_print": True, "printer_state": {}})

    monkeypatch.setattr(printer, "BrotherQLRaster", raster)
    monkeypatch.setattr(printer, "convert", convert)
    monkeypatch.setattr(printer, "send", send)

    return {"raster": raster, "convert": convert, "send": send}


def test_print_sends_instructions(sample_png, no_device_check, fake_brother_ql):
    """The happy path must hand the generated instructions to send()."""
    print_png_bytes(sample_png)

    fake_brother_ql["send"].assert_called_once()
    kwargs = fake_brother_ql["send"].call_args.kwargs
    assert kwargs["instructions"] == ["instructions"]
    assert kwargs["blocking"] is True
    # Identifiers come from config and must be forwarded unchanged.
    assert kwargs["printer_identifier"] == printer.PRINTER
    assert kwargs["backend_identifier"] == printer.BACKEND


def test_print_dither_flag_reaches_convert(sample_png, no_device_check, fake_brother_ql):
    """Photo mode prints with dithering; text mode without."""
    print_png_bytes(sample_png, dither=True)
    assert fake_brother_ql["convert"].call_args.kwargs["dither"] is True

    fake_brother_ql["convert"].reset_mock()
    print_png_bytes(sample_png, dither=False)
    assert fake_brother_ql["convert"].call_args.kwargs["dither"] is False


def test_print_raises_not_connected_on_os_error(
    sample_png, no_device_check, fake_brother_ql
):
    """The device vanishing mid-print is a 'not connected' alert."""
    fake_brother_ql["send"].side_effect = FileNotFoundError("gone")

    with pytest.raises(PrinterAlertError) as info:
        print_png_bytes(sample_png)

    assert info.value.alert_key == "not_connected"
    assert "disconnected" in info.value.user_message


def test_print_raises_not_connected_on_brother_error_about_device(
    sample_png, no_device_check, fake_brother_ql
):
    """brother_ql's own wording for a missing device maps to 'not connected'."""
    fake_brother_ql["send"].side_effect = BrotherQLError("could not open printer")

    with pytest.raises(PrinterAlertError) as info:
        print_png_bytes(sample_png)

    assert info.value.alert_key == "not_connected"


def test_print_raises_generic_error_for_other_brother_errors(
    sample_png, no_device_check, fake_brother_ql
):
    """Anything else from brother_ql is reported as a plain printer error."""
    fake_brother_ql["send"].side_effect = BrotherQLError("unsupported command")

    with pytest.raises(PrinterAlertError) as info:
        print_png_bytes(sample_png)

    assert info.value.alert_key == "print_error"
    assert "unsupported command" in info.value.user_message


def test_print_reports_printer_state_errors(
    sample_png, no_device_check, fake_brother_ql
):
    """Status errors returned after sending go through the error classifier."""
    fake_brother_ql["send"].return_value = {
        "did_print": True,
        "printer_state": {"errors": ["No media"]},
    }

    with pytest.raises(PrinterAlertError) as info:
        print_png_bytes(sample_png)

    assert info.value.alert_key == "no_paper"


def test_print_reports_incomplete_job(sample_png, no_device_check, fake_brother_ql):
    """did_print=False with no error text still deserves a complaint."""
    fake_brother_ql["send"].return_value = {
        "did_print": False,
        "printer_state": {"errors": []},
    }

    with pytest.raises(PrinterAlertError) as info:
        print_png_bytes(sample_png)

    assert info.value.alert_key == "print_error"
    assert "did not complete" in info.value.user_message


def test_print_tolerates_non_dict_result(
    sample_png, no_device_check, fake_brother_ql
):
    """If send() returns something unexpected, that is simply 'no error'."""
    fake_brother_ql["send"].return_value = None

    print_png_bytes(sample_png)  # must not raise


def test_print_checks_device_before_sending(sample_png, fake_brother_ql, monkeypatch):
    """check_device_available() runs first, so a missing device stops everything."""
    def unavailable():
        raise PrinterAlertError("not_connected", "🔌 Printer not connected.")

    monkeypatch.setattr(printer, "check_device_available", unavailable)

    with pytest.raises(PrinterAlertError):
        print_png_bytes(sample_png)

    fake_brother_ql["send"].assert_not_called()