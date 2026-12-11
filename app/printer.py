import os
import logging
from io import BytesIO
from pathlib import Path
from PIL import Image as PILImage
from PIL import ImageOps
from brother_ql.conversion import convert
from brother_ql.backends.helpers import send
from brother_ql.raster import BrotherQLRaster
from brother_ql.exceptions import BrotherQLError
from app.config import MODEL, BACKEND, PRINTER, LABEL_SIZE
from app.i18n import _

logger = logging.getLogger(__name__)


class PrinterAlertError(Exception):
    def __init__(self, alert_key: str, user_message: str):
        super().__init__(user_message)
        self.alert_key = alert_key
        self.user_message = user_message


def classify_printer_errors(errors: list[str]) -> PrinterAlertError:
    joined = " ".join(errors).lower()
    if "no media" in joined or "end of media" in joined or "paper" in joined:
        return PrinterAlertError(
            "no_paper",
            _("🧻 Paper roll finished! Please load a new %(label)smm roll.", label=LABEL_SIZE),
        )
    if "cover" in joined:
        return PrinterAlertError(
            "cover_open", _("🔓 Printer cover is open! Please close it.")
        )
    if "media" in joined or "width" in joined or "incompatible" in joined:
        return PrinterAlertError(
            "wrong_label",
            _("📏 Wrong label roll installed (expected %(label)smm).", label=LABEL_SIZE),
        )
    return PrinterAlertError(
        "print_error", _("⚠️ Printer error: %(errors)s", errors=", ".join(errors))
    )


def check_device_available() -> None:
    if BACKEND == "linux_kernel" and PRINTER.startswith("file://"):
        dev_path = Path(PRINTER.removeprefix("file://"))
        if not dev_path.exists():
            raise PrinterAlertError(
                "not_connected", _("🔌 Printer not connected or powered off.")
            )
        if not os.access(dev_path, os.R_OK | os.W_OK):
            raise PrinterAlertError(
                "not_connected", _("🔒 Permission denied accessing printer device.")
            )


def prepare_photo_preview(png_bytes: bytes) -> bytes:
    with PILImage.open(BytesIO(png_bytes)) as image:
        printer_image = ImageOps.invert(image.convert("L"))
        printer_image = printer_image.convert(
            "1",
            dither=PILImage.Dither.FLOYDSTEINBERG,
        )
        preview_image = ImageOps.invert(printer_image.convert("L"))
        preview = BytesIO()
        preview_image.save(preview, format="PNG")
        return preview.getvalue()


def print_png_bytes(png_bytes: bytes, *, dither: bool = False) -> None:
    check_device_available()

    pil_img = PILImage.open(BytesIO(png_bytes))
    qlr = BrotherQLRaster(MODEL)
    qlr.exception_on_warning = True
    instructions = convert(
        qlr=qlr,
        images=[pil_img],
        label=LABEL_SIZE,
        rotate="0",
        threshold=70.0,
        dither=dither,
        compress=False,
        red=False,
        dpi_600=False,
        hq=True,
        cut=True,
    )

    try:
        result = send(
            instructions=instructions,
            printer_identifier=PRINTER,
            backend_identifier=BACKEND,
            blocking=True,
        )
    except (FileNotFoundError, PermissionError, OSError) as e:
        logger.error("OS/USB device error: %s", e)
        raise PrinterAlertError(
            "not_connected", _("🔌 Printer disconnected while printing.")
        ) from e
    except BrotherQLError as e:
        msg = str(e).lower()
        logger.error("BrotherQLError: %s", e)
        if any(k in msg for k in ("no device", "not found", "open")):
            raise PrinterAlertError(
                "not_connected", _("🔌 Printer not connected or powered off.")
            ) from e
        raise PrinterAlertError(
            "print_error", _("⚠️ Printer error: %(error)s", error=e)
        ) from e

    if isinstance(result, dict):
        errors = (result.get("printer_state") or {}).get("errors") or []
        if errors:
            raise classify_printer_errors(errors)
        if not result.get("did_print", True):
            raise PrinterAlertError(
                "print_error", _("⚠️ Printer did not complete the print job.")
            )
