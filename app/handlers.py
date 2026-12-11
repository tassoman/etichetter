import logging
from io import BytesIO
from telegram import (
    Update,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyKeyboardRemove,
)
from telegram.ext import ContextTypes
from telegram.helpers import escape_markdown
from app.config import (
    ALLOWED_USERS,
    ADMIN_USER_ID,
    MODEL,
    LABEL_SIZE,
    AUDIO_DIR,
)
from app.i18n import _, ngettext
from app.image_processor import prepare_label_bytes
from app.printer import print_png_bytes, prepare_photo_preview, PrinterAlertError
from app.alerts import send_printer_alert
from app.status import build_status_text
from app.stats import (
    build_newroll_text,
    build_overall_text,
    build_roll_text,
    build_today_text,
    is_too_tall,
    label_height_mm,
    record_print,
    too_tall_message,
)

logger = logging.getLogger(__name__)


def is_authorized(user_id: int) -> bool:
    return not ALLOWED_USERS or user_id in ALLOWED_USERS


def is_admin(user_id: int) -> bool:
    return ADMIN_USER_ID is not None and user_id == ADMIN_USER_ID


def _record_print_safely(user, height_mm: float, mode: str) -> None:
    """Log a successful print without ever breaking the print flow.

    Statistics are a side feature: a database problem must not turn a printed
    sticker into an error message for the user.
    """
    try:
        record_print(
            user_id=user.id,
            display_name=user.full_name or None,
            username=user.username or None,
            height_mm=height_mm,
            mode=mode,
        )
    except Exception:  # noqa: BLE001 - statistics are best effort
        logger.exception("Failed to record print statistics")


def build_action_keyboard(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(_("📝 Text / Barcode"), callback_data="print:text"),
            InlineKeyboardButton(_("🖼️ Photo / Image"), callback_data="print:photo"),
        ]
    ]
    if is_admin(user_id):
        rows.append(
            [
                InlineKeyboardButton(_("👁️ Preview Text"), callback_data="preview:text"),
                InlineKeyboardButton(_("👁️ Preview Photo"), callback_data="preview:photo"),
            ]
        )
    return InlineKeyboardMarkup(rows)


def mode_label(mode: str) -> str:
    """Button-style name of a print mode."""
    return _("Text / Barcode") if mode == "text" else _("Photo / Image")


def mode_name(mode: str) -> str:
    """Sentence-style name of a print mode."""
    return _("text mode") if mode == "text" else _("photo mode")


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if not is_authorized(user_id):
        return

    admin_note = (
        "\n" + _("🔧 *Admin mode active:* Preview & `/test_audio` enabled.")
        if is_admin(user_id)
        else ""
    )
    instructions = _(
        "🖨️ **Brother %(model)s (%(label)smm) Label Printer**\n\n"
        "1️⃣ Attach an **image** (photo or file) or a **static sticker**.\n"
        "2️⃣ Tap **Text / Barcode** or **Photo / Image** to print.\n"
        "%(admin_note)s",
        model=escape_markdown(str(MODEL), version=1),
        label=escape_markdown(str(LABEL_SIZE), version=1),
        admin_note=admin_note,
    )

    await update.message.reply_text(
        instructions,
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown",
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return

    started_at = context.application.bot_data.get("status_started_at")
    await update.message.reply_text(build_status_text(started_at))


async def cmd_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return

    await update.message.reply_text(build_today_text())


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return

    await update.message.reply_text(build_overall_text())


async def cmd_roll(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return

    await update.message.reply_text(build_roll_text())


async def cmd_newroll(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return

    await update.message.reply_text(build_newroll_text())


async def cmd_test_audio(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return

    chat_id = update.effective_chat.id

    if context.args:
        alert_key = context.args[0].removesuffix(".ogg").removesuffix(".mp3")
        await send_printer_alert(
            chat_id,
            context,
            PrinterAlertError(
                alert_key,
                _("🔊 Test alert: `%(key)s`", key=escape_markdown(alert_key, version=1)),
            ),
        )
        return

    audio_files = sorted(
        p for p in AUDIO_DIR.iterdir() if p.is_file() and p.suffix.lower() in (".ogg", ".mp3")
    )

    if not audio_files:
        await update.message.reply_text(
            _("No `.ogg` or `.mp3` files found in `%(dir)s`.", dir=AUDIO_DIR),
            parse_mode="Markdown",
        )
        return

    await update.message.reply_text(
        ngettext(
            "Found %(n)s audio file. Playing back...",
            "Found %(n)s audio files. Playing back...",
            len(audio_files),
            n=len(audio_files),
        )
    )
    for audio_path in audio_files:
        await send_printer_alert(
            chat_id,
            context,
            PrinterAlertError(
                audio_path.stem,
                _("🔊 `%(name)s`", name=escape_markdown(audio_path.name, version=1)),
            ),
        )


async def handle_image(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if not is_authorized(user_id):
        await update.message.reply_text(_("Unauthorized user."))
        return

    msg = update.message
    if msg.photo:
        tg_file = await msg.photo[-1].get_file()
    elif msg.document and msg.document.mime_type and msg.document.mime_type.startswith("image/"):
        tg_file = await msg.document.get_file()
    elif msg.sticker and not msg.sticker.is_animated and not msg.sticker.is_video:
        tg_file = await msg.sticker.get_file()
    else:
        return

    raw_bytes = bytes(await tg_file.download_as_bytearray())
    context.user_data["pending_image"] = raw_bytes

    await msg.reply_text(
        _("Select print mode:"),
        reply_markup=build_action_keyboard(user_id),
    )


async def handle_unsupported_attachment(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update.effective_user.id):
        return

    await update.message.reply_text(
        _("🚫 Only images (photos or PNG/JPG/WEBP files) and static stickers are allowed.")
    )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    if not is_authorized(user_id):
        return

    data = query.data or ""
    raw_bytes = context.user_data.get("pending_image")

    if not raw_bytes:
        await query.edit_message_text(
            _("⚠️ Image expired. Please attach an image or sticker again.")
        )
        return

    # Admin-only preview actions
    if data.startswith("preview:"):
        if not is_admin(user_id):
            await query.answer(_("Admin only."), show_alert=True)
            return

        mode = data.split(":", 1)[1]
        await query.edit_message_text(
            _("Generating preview (%(mode)s)...", mode=mode_name(mode))
        )
        try:
            processed_png = prepare_label_bytes(raw_bytes, mode)
            if mode == "photo":
                processed_png = prepare_photo_preview(processed_png)
            await query.delete_message()
            await query.message.reply_document(
                document=BytesIO(processed_png),
                filename=f"preview_{mode}.png",
                caption=_("👁️ Preview (%(mode)s)", mode=mode_name(mode)),
            )
            await query.message.reply_text(
                _("Ready to print? Choose a mode:"),
                reply_markup=build_action_keyboard(user_id),
            )
        except Exception as e:
            logger.exception("Preview generation failed")
            await query.edit_message_text(
                _("❌ Preview failed: %(error)s", error=e)
            )
        return

    # Print actions ("print:text" or "print:photo")
    if data.startswith("print:"):
        mode = data.split(":", 1)[1]
        await query.edit_message_text(
            _("🖨️ Printing (%(label)s)...", label=mode_label(mode))
        )

        try:
            processed_png = prepare_label_bytes(raw_bytes, mode)
            height_mm = label_height_mm(processed_png)
            if is_too_tall(height_mm):
                await query.edit_message_text(too_tall_message(height_mm))
                return
            print_png_bytes(processed_png, dither=mode == "photo")
            context.user_data.pop("pending_image", None)
            _record_print_safely(query.from_user, height_mm, mode)
            await query.edit_message_text(_("✅ Your label was printed, enjoy it!"))
        except PrinterAlertError as alert_err:
            await query.edit_message_text(_("❌ Print aborted (see alert below)."))
            await send_printer_alert(query.message.chat_id, context, alert_err)
        except Exception as e:
            logger.exception("Print failed")
            await query.edit_message_text(_("❌ Print failed."))
            await send_printer_alert(
                query.message.chat_id,
                context,
                PrinterAlertError("print_error", _("⚠️ Error: %(error)s", error=e)),
            )
