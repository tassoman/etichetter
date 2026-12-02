import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = BASE_DIR / "audio"

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
ADMIN_USER_ID = int(os.environ["ADMIN_TELEGRAM_USER"]) if os.getenv("ADMIN_TELEGRAM_USER") else None
ALLOWED_USERS = {
    int(uid)
    for uid in os.getenv("ALLOWED_TELEGRAM_USERS", "").split(",")
    if uid.strip()
}

MODEL = os.getenv("BROTHER_QL_MODEL", "QL-550")
BACKEND = os.getenv("BROTHER_QL_BACKEND", "linux_kernel")
PRINTER = os.getenv("BROTHER_QL_PRINTER", "file:///dev/usb/lp0")
LABEL_SIZE = os.getenv("BROTHER_QL_LABEL", "62")
TARGET_WIDTH = int(os.getenv("BROTHER_QL_WIDTH", "696"))
