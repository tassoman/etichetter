import argparse
import logging
from telegram.ext import (
    Application,
    MessageHandler,
    CommandHandler,
    CallbackQueryHandler,
    filters,
)
from app.config import BOT_TOKEN, AUDIO_DIR, LOG_LEVEL
from app.bluetooth import setup_bluetooth_obex, shutdown_bluetooth_obex
from app.handlers import (
    cmd_start,
    cmd_test_audio,
    handle_image,
    handle_unsupported_attachment,
    handle_callback,
)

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
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(setup_bluetooth_obex)
        .post_shutdown(shutdown_bluetooth_obex)
        .build()
    )

    # Commands
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("test_audio", cmd_test_audio))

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

    app.run_polling()


if __name__ == "__main__":
    main()
