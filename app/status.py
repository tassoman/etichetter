"""Bot online/offline status tracking and admin notifications.

State is persisted to a small JSON file so that downtime survives restarts and
crashes. A periodic heartbeat (``getMe``) detects connection loss, because
PTB's polling retry loop swallows timeouts and retries forever.
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from telegram.error import RetryAfter

from app.config import (
    ADMIN_USER_ID,
    STATUS_FAILURE_THRESHOLD,
    STATUS_HEARTBEAT_SECONDS,
    STATUS_STATE_FILE,
)
from app.i18n import _, format_decimal_local, ngettext
from app.netinfo import collect_ips, format_ips

logger = logging.getLogger(__name__)

_DEFAULT_STATE: dict[str, str | None] = {
    "status": "offline",
    "since": None,
    "last_online_at": None,
    "last_offline_at": None,
    "last_offline_reason": None,
    "last_offline_detail": None,
    "heartbeat_at": None,
    "private_ip": None,
    "public_ipv4": None,
    "public_ipv6": None,
}

_HEARTBEAT_TASK_KEY = "status_heartbeat_task"
_STARTED_AT_KEY = "status_started_at"
_SHUTTING_DOWN_KEY = "status_shutting_down"


# --------------------------------------------------------------------------- #
# Time helpers
# --------------------------------------------------------------------------- #
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def format_duration(delta: timedelta) -> str:
    """Render a duration as ``"2 days, 3 hours, 15 minutes"``."""
    total_seconds = int(delta.total_seconds())
    if total_seconds < 60:
        return _("less than a minute")

    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60

    parts: list[str] = []
    if days:
        parts.append(
            ngettext("%(n)s day", "%(n)s days", days, n=format_decimal_local(days, "#,##0"))
        )
    if hours:
        parts.append(
            ngettext("%(n)s hour", "%(n)s hours", hours, n=format_decimal_local(hours, "#,##0"))
        )
    if minutes:
        parts.append(
            ngettext(
                "%(n)s minute",
                "%(n)s minutes",
                minutes,
                n=format_decimal_local(minutes, "#,##0"),
            )
        )
    return ", ".join(parts) if parts else _("less than a minute")


def describe_reason(code: str | None, detail: str | None = None) -> str:
    """Human-readable offline reason."""
    if code == "service_stopped":
        return _("service was stopped")
    if code == "connection_lost":
        return _("connection to Telegram failed")
    if code == "unexpected":
        return _("unexpected shutdown (crash or kill)")
    if code:
        return code
    return _("unknown")


# --------------------------------------------------------------------------- #
# Persistence
# --------------------------------------------------------------------------- #
def load_state() -> dict[str, str | None]:
    try:
        with open(STATUS_STATE_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        logger.info("Status state file %s not found, using defaults", STATUS_STATE_FILE)
        return dict(_DEFAULT_STATE)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Cannot read status state file %s: %s", STATUS_STATE_FILE, exc)
        return dict(_DEFAULT_STATE)

    if not isinstance(data, dict):
        logger.warning("Status state file %s has unexpected content", STATUS_STATE_FILE)
        return dict(_DEFAULT_STATE)

    state = dict(_DEFAULT_STATE)
    state.update({key: value for key, value in data.items() if key in _DEFAULT_STATE})
    return state


def save_state(state: dict[str, str | None]) -> None:
    try:
        STATUS_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = STATUS_STATE_FILE.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, STATUS_STATE_FILE)
    except OSError as exc:
        logger.warning("Cannot write status state file %s: %s", STATUS_STATE_FILE, exc)


def record_online(
    private_ip: str | None = None,
    public_ipv4: str | None = None,
    public_ipv6: str | None = None,
) -> dict[str, str | None]:
    state = load_state()
    now = _now()
    if state.get("status") != "online":
        state["since"] = _iso(now)
    state["status"] = "online"
    state["last_online_at"] = _iso(now)
    state["heartbeat_at"] = _iso(now)
    if private_ip is not None:
        state["private_ip"] = private_ip
    if public_ipv4 is not None:
        # IPv4 is reliable: drop any previously stored IPv6 fallback.
        state["public_ipv4"] = public_ipv4
        state["public_ipv6"] = None
    elif public_ipv6 is not None:
        state["public_ipv6"] = public_ipv6
    save_state(state)
    return state


def record_offline(
    reason: str,
    detail: str | None = None,
    since: datetime | None = None,
    override_reason: bool = False,
) -> dict[str, str | None]:
    """Mark the bot offline.

    Idempotent by default: if the bot is already offline, the earliest ``since``
    and the original reason are kept, so repeated heartbeat failures do not
    reset the clock.

    ``override_reason=True`` keeps the earliest ``since`` but replaces the
    reason. This is used on a graceful stop: the bot may already have been
    marked offline by a failed heartbeat, yet the operator-initiated stop is the
    event that actually ended the run.
    """
    state = load_state()
    already_offline = state.get("status") == "offline" and state.get("since")

    if already_offline and not override_reason:
        return state

    now = _now()
    state["status"] = "offline"
    if not already_offline:
        state["since"] = _iso(since or now)
    state["last_offline_at"] = _iso(now)
    state["last_offline_reason"] = reason
    state["last_offline_detail"] = detail
    save_state(state)
    return state


def touch_heartbeat() -> dict[str, str | None]:
    state = load_state()
    state["heartbeat_at"] = _iso(_now())
    save_state(state)
    return state


# --------------------------------------------------------------------------- #
# Messaging
# --------------------------------------------------------------------------- #
async def _notify(app, text: str) -> bool:
    if ADMIN_USER_ID is None:
        logger.warning("Admin notifications disabled (ADMIN_TELEGRAM_USER unset)")
        return False
    try:
        await app.bot.send_message(chat_id=ADMIN_USER_ID, text=text)
        return True
    except Exception as exc:  # noqa: BLE001 - notification is best effort
        logger.warning("Failed to notify admin: %s", exc)
        return False


def _online_message(
    downtime: timedelta | None,
    reason_code: str | None,
    reason_detail: str | None,
    private_ip: str,
    public_ipv4: str | None,
    public_ipv6: str | None,
    include_network: bool = True,
) -> str:
    lines = [_("🟢 Bot online")]
    if downtime is not None:
        lines.append("")
        lines.append(_("⏱️ Was offline for %(duration)s", duration=format_duration(downtime)))
        lines.append(_("📋 Reason: %(reason)s", reason=describe_reason(reason_code, reason_detail)))
    if include_network:
        lines.append("")
        lines.append(format_ips(private_ip, public_ipv4, public_ipv6))
    return "\n".join(lines)


def _ips_changed(
    old_private: str | None,
    old_ipv4: str | None,
    old_ipv6: str | None,
    private_ip: str,
    public_ipv4: str | None,
    public_ipv6: str | None,
) -> bool:
    """True when an address differs from the previously stored one.

    IPv4 is primary; IPv6 is only compared when IPv4 is unavailable. A failed
    lookup never counts as a change.
    """
    if old_private and private_ip != "unknown" and private_ip != old_private:
        return True
    if public_ipv4 is not None:
        return old_ipv4 != public_ipv4
    if public_ipv6 is not None:
        return old_ipv6 != public_ipv6
    return False


def build_status_text(started_at: datetime | None = None) -> str:
    """Text for the admin-only ``/status`` command."""
    state = load_state()
    now = _now()
    lines: list[str] = []

    if state.get("status") == "online":
        since = started_at or _parse(state.get("since"))
        uptime = format_duration(now - since) if since else _("unknown")
        lines.append(_("🟢 Status: online"))
        lines.append(_("⏱️ Uptime: %(uptime)s", uptime=uptime))
    else:
        since = _parse(state.get("since"))
        offline_for = format_duration(now - since) if since else _("unknown")
        lines.append(_("🔴 Status: offline"))
        lines.append(_("⏱️ Offline for: %(duration)s", duration=offline_for))
        lines.append(
            _(
                "📋 Reason: %(reason)s",
                reason=describe_reason(
                    state.get("last_offline_reason"), state.get("last_offline_detail")
                ),
            )
        )

    lines.append("")
    lines.append(
        format_ips(
            state.get("private_ip") or "unknown",
            state.get("public_ipv4"),
            state.get("public_ipv6"),
        )
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# IP change detection
# --------------------------------------------------------------------------- #
async def _check_ip_change(app) -> None:
    """Notify only when an address actually changed since the previous status.

    IPv4 is the primary address. IPv6 is only consulted when the IPv4 lookup is
    unavailable, and it is only compared against a previously observed IPv6
    value. Whenever IPv4 is available the stored IPv6 is discarded, so a
    transient IPv4 failure (interface flap) can never produce a false
    "IP changed" notification.
    """
    state = load_state()
    private_ip, public_ipv4, public_ipv6 = await collect_ips()

    if public_ipv4 is None and public_ipv6 is None:
        logger.warning("IP check skipped: no public address available")
        return

    old_private = state.get("private_ip")
    old_ipv4 = state.get("public_ipv4")
    old_ipv6 = state.get("public_ipv6")

    # A failed private lookup must not be treated as a change.
    if private_ip == "unknown" and old_private:
        private_ip = old_private

    changes: list[str] = []
    if old_private and private_ip != old_private:
        changes.append(_("private %(old)s -> %(new)s", old=old_private, new=private_ip))

    if public_ipv4 is not None:
        # IPv4 is reliable: it is the only address that matters.
        if old_ipv4 and public_ipv4 != old_ipv4:
            changes.append(
                _("public IPv4 %(old)s -> %(new)s", old=old_ipv4, new=public_ipv4)
            )
        state["public_ipv4"] = public_ipv4
        state["public_ipv6"] = None
    else:
        # IPv4 unavailable: fall back to IPv6, compared only with a previous IPv6.
        if old_ipv6 and public_ipv6 != old_ipv6:
            changes.append(
                _("public IPv6 %(old)s -> %(new)s", old=old_ipv6, new=public_ipv6)
            )
        state["public_ipv6"] = public_ipv6

    state["private_ip"] = private_ip
    save_state(state)

    if not changes:
        return

    logger.warning("IP address changed: %s", "; ".join(changes))
    await _notify(
        app,
        _(
            "🌐 IP address changed\n\n%(ips)s",
            ips=format_ips(private_ip, public_ipv4, public_ipv6),
        ),
    )


# --------------------------------------------------------------------------- #
# Heartbeat
# --------------------------------------------------------------------------- #
async def heartbeat_loop(app) -> None:
    """Ping the Telegram API every ``STATUS_HEARTBEAT_SECONDS``.

    Logs one ``WARNING`` line per attempt so a missing line in the journal is
    itself a signal that the process is dead.
    """
    failures = 0
    first_failure_at: datetime | None = None
    outage_recorded = False

    while True:
        await asyncio.sleep(STATUS_HEARTBEAT_SECONDS)

        # A graceful stop is in progress: do not interpret teardown errors as
        # a connection outage.
        if app.bot_data.get(_SHUTTING_DOWN_KEY):
            logger.warning("Heartbeat stopped (shutdown in progress)")
            return

        try:
            await app.bot.get_me()
        except RetryAfter as exc:
            # The API answered, so we are still online.
            logger.warning("Heartbeat OK (rate limited): %s", exc)
            failures = 0
            first_failure_at = None
            touch_heartbeat()
            continue
        except Exception as exc:  # noqa: BLE001 - any failure counts
            if app.bot_data.get(_SHUTTING_DOWN_KEY):
                logger.warning("Heartbeat stopped (shutdown in progress)")
                return
            failures += 1
            if first_failure_at is None:
                first_failure_at = _now()
            if outage_recorded:
                logger.warning(
                    "Heartbeat FAILED (still offline, %d failures): %s", failures, exc
                )
            else:
                logger.warning(
                    "Heartbeat FAILED (%d/%d): %s - retrying in %ds",
                    failures,
                    STATUS_FAILURE_THRESHOLD,
                    exc,
                    STATUS_HEARTBEAT_SECONDS,
                )
            if failures >= STATUS_FAILURE_THRESHOLD and not outage_recorded:
                record_offline("connection_lost", str(exc), since=first_failure_at)
                outage_recorded = True
                logger.warning(
                    "Declared offline after %d consecutive failed heartbeats", failures
                )
            continue

        # Success
        state = touch_heartbeat()
        if outage_recorded and first_failure_at is not None:
            downtime = _now() - first_failure_at
            logger.warning("Back online after %s", format_duration(downtime))
            private_ip, public_ipv4, public_ipv6 = await collect_ips()
            ips_changed = _ips_changed(
                state.get("private_ip"),
                state.get("public_ipv4"),
                state.get("public_ipv6"),
                private_ip,
                public_ipv4,
                public_ipv6,
            )
            await _notify(
                app,
                _online_message(
                    downtime,
                    "connection_lost",
                    None,
                    private_ip,
                    public_ipv4,
                    public_ipv6,
                    include_network=ips_changed,
                ),
            )
            record_online(
                private_ip=private_ip, public_ipv4=public_ipv4, public_ipv6=public_ipv6
            )
            outage_recorded = False
        else:
            started_at = app.bot_data.get(_STARTED_AT_KEY)
            uptime = format_duration(_now() - started_at) if started_at else "unknown"
            logger.warning("Heartbeat OK (online, uptime %s)", uptime)

        failures = 0
        first_failure_at = None

        # Public IP is checked every two heartbeats, driven by minute parity.
        if _now().minute % 2 == 0:
            await _check_ip_change(app)


# --------------------------------------------------------------------------- #
# Lifecycle hooks
# --------------------------------------------------------------------------- #
async def on_startup(app) -> None:
    """``post_init``: report online, downtime and addresses, then start heartbeat."""
    app.bot_data[_STARTED_AT_KEY] = _now()

    state = load_state()
    previous_status = state.get("status")
    downtime: timedelta | None = None
    reason_code: str | None = None
    reason_detail: str | None = None

    if previous_status == "offline":
        since = _parse(state.get("since"))
        if since:
            downtime = _now() - since
            reason_code = state.get("last_offline_reason")
            reason_detail = state.get("last_offline_detail")
    elif previous_status == "online":
        # The process died without a clean stop.
        last_seen = _parse(state.get("heartbeat_at")) or _parse(state.get("since"))
        if last_seen:
            downtime = _now() - last_seen
        reason_code = "unexpected"

    private_ip, public_ipv4, public_ipv6 = await collect_ips()
    ips_changed = _ips_changed(
        state.get("private_ip"),
        state.get("public_ipv4"),
        state.get("public_ipv6"),
        private_ip,
        public_ipv4,
        public_ipv6,
    )
    record_online(private_ip=private_ip, public_ipv4=public_ipv4, public_ipv6=public_ipv6)

    logger.warning(
        "Bot online (previous status: %s, downtime: %s, IPs changed: %s)",
        previous_status,
        format_duration(downtime) if downtime else "none",
        ips_changed,
    )
    await _notify(
        app,
        _online_message(
            downtime,
            reason_code,
            reason_detail,
            private_ip,
            public_ipv4,
            public_ipv6,
            include_network=ips_changed,
        ),
    )

    task = asyncio.create_task(heartbeat_loop(app), name="status-heartbeat")
    app.bot_data[_HEARTBEAT_TASK_KEY] = task


async def on_shutdown(app) -> None:
    """``post_stop``: stop the heartbeat, record the offline event, notify admin."""
    # Signal the heartbeat first so teardown errors are not mistaken for an outage.
    app.bot_data[_SHUTTING_DOWN_KEY] = True

    task = app.bot_data.pop(_HEARTBEAT_TASK_KEY, None)
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    # The operator stopped the service: this reason wins over any outage that a
    # failed heartbeat may have recorded just before shutdown.
    state = record_offline("service_stopped", override_reason=True)
    logger.warning("Bot going offline (service stopped)")

    await _notify(
        app,
        _(
            "🔴 Bot going offline\n📋 Reason: %(reason)s",
            reason=describe_reason(
                state.get("last_offline_reason"), state.get("last_offline_detail")
            ),
        ),
    )
