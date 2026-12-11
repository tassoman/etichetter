import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = BASE_DIR / "audio"

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# Language for messages that have no user context (admin alerts, heartbeat,
# startup/shutdown). Per-user messages follow the Telegram UI language instead.
# Supported: en, it. An unsupported value falls back to English.
BOT_LANGUAGE = os.getenv("BOT_LANGUAGE", "en")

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

# Print statistics
STATS_DB_FILE = Path(
    os.getenv("STATS_DB_FILE") or str(BASE_DIR / "state" / "stats.sqlite3")
)
# Empty means "use the server's local timezone" for the /today day boundary.
STATS_TIMEZONE = os.getenv("STATS_TIMEZONE") or ""

# Bot status reporting
STATUS_STATE_FILE = Path(
    os.getenv("STATUS_STATE_FILE") or str(BASE_DIR / "state" / "bot_status.json")
)
STATUS_HEARTBEAT_SECONDS = int(os.getenv("STATUS_HEARTBEAT_SECONDS") or "60")
STATUS_FAILURE_THRESHOLD = int(os.getenv("STATUS_FAILURE_THRESHOLD") or "2")
PUBLIC_IP_URL = os.getenv("PUBLIC_IP_URL") or "https://ipv4.myip.wtf/json"
PUBLIC_IP_FALLBACK_URL = os.getenv("PUBLIC_IP_FALLBACK_URL") or "https://myip.wtf/json"
