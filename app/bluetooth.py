import asyncio
import logging
import os
import uuid
from pathlib import Path
from dbus_next.aio import MessageBus
from dbus_next.service import ServiceInterface, method
from dbus_next import BusType, DBusError
from telegram.ext import Application

from app.config import ADMIN_USER_ID
from app.image_processor import prepare_label_bytes
from app.printer import print_png_bytes, PrinterAlertError

logger = logging.getLogger(__name__)

AGENT_PATH = "/org/etichetter/obex_agent"
BT_TMP_DIR = Path("/tmp/etichetter-bt")
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB max

ALLOWED_IMAGE_SIGNATURES = (
    b"\xff\xd8\xff",         # JPEG
    b"\x89PNG\r\n\x1a\n",    # PNG
    b"GIF87a",               # GIF87a
    b"GIF89a",               # GIF89a
    b"BM",                   # BMP
)


def is_valid_image_bytes(data: bytes) -> bool:
    if not data:
        return False
    if data.startswith(ALLOWED_IMAGE_SIGNATURES):
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    return False


def ensure_secure_tmp_dir() -> Path:
    BT_TMP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(BT_TMP_DIR, 0o700)
    return BT_TMP_DIR


class EtichetterObexAgent(ServiceInterface):
    def __init__(self, app: Application, print_lock: asyncio.Lock) -> None:
        super().__init__("org.bluez.obex.Agent1")
        self._app = app
        self._print_lock = print_lock

    @method()
    def Release(self) -> None:
        logger.info("OBEX Agent released by BlueZ")

    @method()
    def Cancel(self) -> None:
        logger.warning("OBEX transfer cancelled by remote device")

    @method()
    async def AuthorizePush(self, transfer: "o") -> "s":
        bus = self._app.bot_data["dbus_session"]
        introspection = await bus.introspect("org.bluez.obex", transfer)
        proxy = bus.get_proxy_object("org.bluez.obex", transfer, introspection)
        props = proxy.get_interface("org.freedesktop.DBus.Properties")

        try:
            size_var = await props.call_get("org.bluez.obex.Transfer1", "Size")
            file_size = int(size_var.value)
        except Exception:
            file_size = 0

        if file_size > MAX_FILE_SIZE:
            logger.warning("Rejected oversized Bluetooth transfer (%d bytes)", file_size)
            raise DBusError("org.bluez.obex.Error.Rejected", "File too large")

        tmp_dir = ensure_secure_tmp_dir()
        safe_path = tmp_dir / f"bt_label_{uuid.uuid4().hex}"
        logger.info("Accepting incoming Bluetooth push -> %s", safe_path)

        asyncio.create_task(self._watch_and_print(transfer, safe_path))
        return str(safe_path)

    async def _watch_and_print(self, transfer: str, safe_path: Path) -> None:
        bus = self._app.bot_data["dbus_session"]
        try:
            introspection = await bus.introspect("org.bluez.obex", transfer)
            proxy = bus.get_proxy_object("org.bluez.obex", transfer, introspection)
            props = proxy.get_interface("org.freedesktop.DBus.Properties")

            while True:
                status_var = await props.call_get("org.bluez.obex.Transfer1", "Status")
                status = status_var.value
                if status == "complete":
                    break
                if status == "error":
                    logger.warning("Bluetooth transfer failed")
                    return
                await asyncio.sleep(0.2)

            if not safe_path.is_file() or safe_path.is_symlink():
                return

            # Rimuovi ogni permesso di esecuzione e accesso ad altri utenti
            os.chmod(safe_path, 0o600)

            if safe_path.stat().st_size > MAX_FILE_SIZE:
                logger.warning("Bluetooth file exceeded max size after transfer")
                return

            raw_bytes = safe_path.read_bytes()
        except Exception:
            logger.exception("Error receiving Bluetooth file")
            return
        finally:
            try:
                safe_path.unlink(missing_ok=True)
            except Exception:
                pass

        if not is_valid_image_bytes(raw_bytes):
            logger.warning("Ignored non-image file received via Bluetooth")
            return

        async with self._print_lock:
            try:
                loop = asyncio.get_running_loop()
                processed_png = await loop.run_in_executor(
                    None, prepare_label_bytes, raw_bytes, "photo"
                )
                await loop.run_in_executor(
                    None, lambda: print_png_bytes(processed_png, dither=True)
                )
                logger.info("Printed Bluetooth image successfully (photo mode)")
            except PrinterAlertError as alert_err:
                logger.error("Printer alert during Bluetooth print: %s", alert_err)
                if ADMIN_USER_ID:
                    await self._app.bot.send_message(
                        chat_id=ADMIN_USER_ID,
                        text=f"📲 Bluetooth print aborted: {alert_err}",
                    )
            except Exception as e:
                logger.exception("Bluetooth print failed")
                if ADMIN_USER_ID:
                    await self._app.bot.send_message(
                        chat_id=ADMIN_USER_ID,
                        text=f"⚠️ Bluetooth print error: {e}",
                    )


async def setup_bluetooth_obex(app: Application) -> None:
    ensure_secure_tmp_dir()
    print_lock = asyncio.Lock()
    app.bot_data["printer_lock"] = print_lock

    bus = await MessageBus(bus_type=BusType.SESSION).connect()
    app.bot_data["dbus_session"] = bus

    agent = EtichetterObexAgent(app, print_lock)
    bus.export(AGENT_PATH, agent)

    introspection = await bus.introspect("org.bluez.obex", "/org/bluez/obex")
    proxy = bus.get_proxy_object("org.bluez.obex", "/org/bluez/obex", introspection)
    agent_mgr = proxy.get_interface("org.bluez.obex.AgentManager1")
    await agent_mgr.call_register_agent(AGENT_PATH)
    logger.info("Bluetooth OBEX agent registered on %s", AGENT_PATH)


async def shutdown_bluetooth_obex(app: Application) -> None:
    bus = app.bot_data.get("dbus_session")
    if bus:
        bus.disconnect()
