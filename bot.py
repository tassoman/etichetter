import argparse
import logging
from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    CommandHandler,
    CallbackQueryHandler,
    TypeHandler,
    filters,
)
from app.config import BOT_TOKEN, AUDIO_DIR, LOG_LEVEL
from app.i18n import compile_catalogs, set_language_from_update
from app.handlers import (
    cmd_start,
    cmd_status,
    cmd_test_audio,
    cmd_today,
    cmd_stats,
    cmd_roll,
    cmd_newroll,
    handle_image,
    handle_unsupported_attachment,
    handle_callback,
)
from app.status import on_shutdown, on_startup

LOG_LEVEL_CHOICES = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def parse_log_level(value: str) -> str:
    level = value.upper()
    if level not in LOG_LEVEL_CHOICES:
        raise argparse.ArgumentTypeError(
            f"invalid log level {value!r}; choose from {', '.join(LOG_LEVEL_CHOICES)}"
        )
    return level


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--log-level",
        type=parse_log_level,
        choices=LOG_LEVEL_CHOICES,
        default=LOG_LEVEL,
        help=f"Set the logging level (default: {LOG_LEVEL})",
    )
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()

    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=args.log_level,
    )

    AUDIO_DIR.mkdir(exist_ok=True)
    compile_catalogs()
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(on_startup)
        .post_stop(on_shutdown)
        .build()
    )

    # Language selection runs before every other handler (group -1) and does
    # not stop them: it only records the sender's Telegram UI language.
    app.add_handler(
        TypeHandler(Update, set_language_from_update), group=-1
    )

    # Commands
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("test_audio", cmd_test_audio))
    app.add_handler(CommandHandler("today", cmd_today))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("roll", cmd_roll))
    app.add_handler(CommandHandler("newroll", cmd_newroll))

    # Allowed Media: Photos, Image Files, and Static Stickers
    allowed_media = filters.PHOTO | filters.Document.IMAGE | filters.Sticker.STATIC
    app.add_handler(MessageHandler(allowed_media, handle_image))

    # Reject All Other Attachments
    app.add_handler(
        MessageHandler(
            filters.ATTACHMENT & ~allowed_media,
            handle_unsupported_attachment,
        )
    )

    # Inline Mode / Print / Preview Buttons
    app.add_handler(CallbackQueryHandler(handle_callback))

    app.run_polling(bootstrap_retries=-1)


if __name__ == "__main__":
    main()
