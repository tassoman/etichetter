from pathlib import Path
from telegram.ext import ContextTypes
from app.config import AUDIO_DIR
from app.printer import PrinterAlertError


def find_audio_file(alert_key: str) -> Path | None:
    for key in (alert_key, "print_error"):
        for ext in (".ogg", ".mp3"):
            candidate = AUDIO_DIR / f"{key}{ext}"
            if candidate.is_file():
                return candidate
    return None


async def send_printer_alert(
    chat_id: int, context: ContextTypes.DEFAULT_TYPE, err: PrinterAlertError
) -> None:
    audio_path = find_audio_file(err.alert_key)
    if not audio_path:
        await context.bot.send_message(chat_id=chat_id, text=err.user_message)
        return

    with open(audio_path, "rb") as f:
        if audio_path.suffix.lower() == ".ogg":
            await context.bot.send_voice(chat_id=chat_id, voice=f, caption=err.user_message)
        else:
            await context.bot.send_audio(chat_id=chat_id, audio=f, caption=err.user_message)
