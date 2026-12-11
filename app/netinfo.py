"""Network address discovery for status reports.

Both helpers are best-effort: they never raise and return ``None``/``"unknown"``
when the information cannot be obtained.
"""

import logging
import socket

import httpx

from app.config import PUBLIC_IP_FALLBACK_URL, PUBLIC_IP_URL
from app.i18n import _

logger = logging.getLogger(__name__)

_IP_FIELD = "YourFuckingIPAddress"
_REQUEST_TIMEOUT = 5.0


def get_private_ip() -> str:
    """Return the local LAN address, or ``"unknown"``.

    Uses the UDP-connect trick: no packets are sent, the kernel only picks the
    source address it would use to reach the given destination.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            address = sock.getsockname()[0]
            if address and not address.startswith("0."):
                return address
    except OSError as exc:
        logger.debug("Private IP lookup via UDP socket failed: %s", exc)

    try:
        address = socket.gethostbyname(socket.gethostname())
        if address and not address.startswith("127."):
            return address
    except OSError as exc:
        logger.debug("Private IP lookup via hostname failed: %s", exc)

    return "unknown"


async def _fetch_ip(client: httpx.AsyncClient, url: str) -> str | None:
    response = await client.get(url)
    response.raise_for_status()
    payload = response.json()
    address = payload.get(_IP_FIELD)
    if isinstance(address, str) and address.strip():
        return address.strip()
    return None


async def get_public_ips() -> tuple[str | None, str | None]:
    """Return ``(ipv4, ipv6)`` for the public addresses.

    IPv4 is preferred; the IPv6 endpoint is only queried when the IPv4 lookup
    fails for any reason. At most one of the two values is non-``None`` per
    call, which keeps the request rate inside the service's policy.
    """
    async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT) as client:
        try:
            address = await _fetch_ip(client, PUBLIC_IP_URL)
            if address:
                return address, None
            logger.warning("Public IPv4 lookup returned no address from %s", PUBLIC_IP_URL)
        except Exception as exc:  # noqa: BLE001 - best effort, never raise
            logger.warning("Public IPv4 lookup failed (%s): %s", PUBLIC_IP_URL, exc)

        try:
            address = await _fetch_ip(client, PUBLIC_IP_FALLBACK_URL)
            if address:
                logger.warning(
                    "Public IPv4 unavailable, falling back to IPv6 address from %s",
                    PUBLIC_IP_FALLBACK_URL,
                )
                return None, address
            logger.warning(
                "Public IPv6 lookup returned no address from %s", PUBLIC_IP_FALLBACK_URL
            )
        except Exception as exc:  # noqa: BLE001 - best effort, never raise
            logger.warning("Public IPv6 lookup failed (%s): %s", PUBLIC_IP_FALLBACK_URL, exc)

    return None, None


async def collect_ips() -> tuple[str, str | None, str | None]:
    """Return ``(private_ip, public_ipv4, public_ipv6)``."""
    private_ip = get_private_ip()
    ipv4, ipv6 = await get_public_ips()
    return private_ip, ipv4, ipv6


def format_ips(
    private_ip: str,
    public_ipv4: str | None,
    public_ipv6: str | None,
) -> str:
    """Render the network block used in Telegram messages.

    IPv4 is the primary address. IPv6 is shown only when IPv4 is unavailable,
    i.e. when it is the fallback that was actually used.

    Addresses are identifiers, not prose: they are never localized.
    """
    shown_private = _("unknown") if private_ip == "unknown" else private_ip
    lines = [_("🌐 Network"), _("Private: %(ip)s", ip=shown_private)]
    if public_ipv4:
        lines.append(_("Public:  %(ip)s (IPv4)", ip=public_ipv4))
    elif public_ipv6:
        lines.append(_("Public:  %(ip)s (IPv6)", ip=public_ipv6))
    else:
        lines.append(_("Public:  unavailable"))
    return "\n".join(lines)
