"""Tests for the statistics commands and print recording in ``app/handlers.py``.

The Telegram objects are replaced with ``AsyncMock`` stand-ins, following the
pattern already used in ``tests/test_status_ip_change.py``. Nothing here talks
to Telegram or to a printer.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

import app.handlers as handlers
from app.handlers import (
    cmd_newroll,
    cmd_roll,
    cmd_stats,
    cmd_today,
    handle_callback,
)
from app.printer import PrinterAlertError


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #
def make_update(user_id: int = 4242):
    """An ``Update`` whose message records what was sent to it."""
    update = MagicMock()
    update.effective_user.id = user_id
    update.message.reply_text = AsyncMock()
    return update


def make_context(**user_data):
    """A ``Context`` with a ``user_data`` dict and a fake bot."""
    context = MagicMock()
    context.user_data = dict(user_data)
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.send_voice = AsyncMock()
    context.bot.send_audio = AsyncMock()
    return context


@pytest.fixture
def admin(monkeypatch):
    """Make user 4242 the administrator."""
    monkeypatch.setattr(handlers, "ADMIN_USER_ID", 4242)
    return 4242


# --------------------------------------------------------------------------- #
# Admin gating
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "command, builder",
    [
        (cmd_today, "build_today_text"),
        (cmd_stats, "build_overall_text"),
        (cmd_roll, "build_roll_text"),
        (cmd_newroll, "build_newroll_text"),
    ],
)
async def test_command_replies_for_the_admin(admin, monkeypatch, command, builder):
    """Each command sends the text produced by its builder."""
    monkeypatch.setattr(handlers, builder, lambda: "STATS TEXT")
    update = make_update(admin)

    await command(update, make_context())

    update.message.reply_text.assert_awaited_once_with("STATS TEXT")


@pytest.mark.parametrize(
    "command, builder",
    [
        (cmd_today, "build_today_text"),
        (cmd_stats, "build_overall_text"),
        (cmd_roll, "build_roll_text"),
        (cmd_newroll, "build_newroll_text"),
    ],
)
async def test_command_is_silent_for_a_non_admin(admin, monkeypatch, command, builder):
    """A non-admin gets no reply at all, not even an error."""
    called = MagicMock()
    monkeypatch.setattr(handlers, builder, called)
    update = make_update(admin + 1)

    await command(update, make_context())

    update.message.reply_text.assert_not_awaited()
    called.assert_not_called()


async def test_command_is_silent_when_no_admin_is_configured(monkeypatch):
    """With ``ADMIN_TELEGRAM_USER`` unset nobody is an admin."""
    monkeypatch.setattr(handlers, "ADMIN_USER_ID", None)
    update = make_update(1)

    await cmd_today(update, make_context())

    update.message.reply_text.assert_not_awaited()


# --------------------------------------------------------------------------- #
# handle_callback: recording a successful print
# --------------------------------------------------------------------------- #
def make_query(user_id: int = 4242, data: str = "print:text"):
    """A ``CallbackQuery`` stand-in with the attributes the handler reads."""
    query = MagicMock()
    query.data = data
    query.from_user.id = user_id
    query.from_user.full_name = "Mario Rossi"
    query.from_user.username = "mario"
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.delete_message = AsyncMock()
    query.message.chat_id = 99
    query.message.reply_document = AsyncMock()
    query.message.reply_text = AsyncMock()
    return query


def make_callback_update(query):
    update = MagicMock()
    update.callback_query = query
    return update


@pytest.fixture
def print_pipeline(monkeypatch):
    """Replace image processing and printing with fakes.

    Returns the ``record_print`` fake so a test can assert what was stored.
    """
    monkeypatch.setattr(handlers, "prepare_label_bytes", lambda raw, mode: b"PNG")
    monkeypatch.setattr(handlers, "print_png_bytes", MagicMock())
    monkeypatch.setattr(handlers, "label_height_mm", lambda png: 62.0)
    recorder = MagicMock(return_value=1)
    monkeypatch.setattr(handlers, "record_print", recorder)
    return recorder


async def test_successful_print_is_recorded(admin, print_pipeline):
    """A printed sticker produces exactly one statistics row."""
    query = make_query(admin, "print:text")

    await handle_callback(make_callback_update(query), make_context(pending_image=b"raw"))

    print_pipeline.assert_called_once_with(
        user_id=admin,
        display_name="Mario Rossi",
        username="mario",
        height_mm=62.0,
        mode="text",
    )


async def test_a_label_taller_than_the_limit_is_refused(admin, print_pipeline, monkeypatch):
    """A label above 2.5x the width is never sent to the printer."""
    monkeypatch.setattr(handlers, "label_height_mm", lambda png: 186.0)
    printer = MagicMock()
    monkeypatch.setattr(handlers, "print_png_bytes", printer)
    query = make_query(admin, "print:text")

    await handle_callback(make_callback_update(query), make_context(pending_image=b"raw"))

    printer.assert_not_called()
    print_pipeline.assert_not_called()
    assert "too tall" in query.edit_message_text.await_args.args[0].lower()


async def test_a_label_at_the_limit_is_printed(admin, print_pipeline, monkeypatch):
    """Exactly 2.5x is allowed through."""
    monkeypatch.setattr(handlers, "label_height_mm", lambda png: 155.0)
    printer = MagicMock()
    monkeypatch.setattr(handlers, "print_png_bytes", printer)
    query = make_query(admin, "print:text")

    await handle_callback(make_callback_update(query), make_context(pending_image=b"raw"))

    printer.assert_called_once()
    print_pipeline.assert_called_once()


async def test_a_refused_label_keeps_the_pending_image(admin, print_pipeline, monkeypatch):
    """The user can retry with a different image without re-uploading."""
    monkeypatch.setattr(handlers, "label_height_mm", lambda png: 186.0)
    context = make_context(pending_image=b"raw")
    query = make_query(admin, "print:text")

    await handle_callback(make_callback_update(query), context)

    assert context.user_data["pending_image"] == b"raw"


async def test_photo_print_is_recorded_with_its_mode(admin, print_pipeline):
    """The mode is passed through so text and photo can be counted apart."""
    query = make_query(admin, "print:photo")

    await handle_callback(make_callback_update(query), make_context(pending_image=b"raw"))

    assert print_pipeline.call_args.kwargs["mode"] == "photo"


async def test_failed_print_is_not_recorded(admin, print_pipeline, monkeypatch):
    """A printer error must not create a statistics row."""
    monkeypatch.setattr(
        handlers,
        "print_png_bytes",
        MagicMock(side_effect=PrinterAlertError("no_paper", "no paper")),
    )
    query = make_query(admin, "print:text")

    await handle_callback(make_callback_update(query), make_context(pending_image=b"raw"))

    print_pipeline.assert_not_called()


async def test_recording_failure_does_not_break_the_print(admin, print_pipeline):
    """Statistics are best effort: a DB error still confirms the print."""
    print_pipeline.side_effect = RuntimeError("database is locked")
    query = make_query(admin, "print:text")

    await handle_callback(make_callback_update(query), make_context(pending_image=b"raw"))

    query.edit_message_text.assert_awaited()
    assert "Your label was printed" in query.edit_message_text.await_args.args[0]


async def test_preview_does_not_record_a_print(admin, print_pipeline, monkeypatch):
    """Previews never touch the printer, so they must not be counted."""
    monkeypatch.setattr(handlers, "prepare_photo_preview", lambda png: png)
    query = make_query(admin, "preview:text")

    await handle_callback(make_callback_update(query), make_context(pending_image=b"raw"))

    print_pipeline.assert_not_called()


async def test_expired_image_is_reported_without_recording(admin, print_pipeline):
    """No pending image: nothing is printed and nothing is recorded."""
    query = make_query(admin, "print:text")

    await handle_callback(make_callback_update(query), make_context())

    print_pipeline.assert_not_called()
    assert "expired" in query.edit_message_text.await_args.args[0].lower()
