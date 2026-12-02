import logging
from telegram.ext import (
    Application,
    MessageHandler,
    CommandHandler,
    CallbackQueryHandler,
    filters,
)
from app.config import BOT_TOKEN, AUDIO_DIR
from app.handlers import (
    cmd_start,
    cmd_test_audio,
    handle_image,
    handle_unsupported_attachment,
    handle_callback,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)


def main() -> None:
    AUDIO_DIR.mkdir(exist_ok=True)
    app = Application.builder().token(BOT_TOKEN).build()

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
