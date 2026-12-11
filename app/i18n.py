"""Translation and locale-aware formatting.

English is the *source* language: every ``msgid`` is the English text, so no
``en`` catalog is needed and an untranslated string falls back to itself.

Two independent concerns live here:

* **Messages** - GNU ``gettext`` (stdlib) reads ``locales/<lang>.mo``.
  Catalogs are compiled from ``.po`` at startup, so contributors only ever
  edit ``.po`` files.
* **Formatting** - ``Babel`` supplies CLDR data for decimal separators, dates,
  times and text direction. Units stay metric: Babel is never asked to convert
  millimetres to inches.

Security notes (see CONTRIBUTING.md):

* Translated text is never passed to ``str.format``. Only ``%``-mapping is
  used, which cannot traverse attributes or items, so a malicious ``.po``
  cannot reach into Python objects.
* A broken translation (wrong placeholder, stray ``%``) is caught and the
  English ``msgid`` is used instead, so a bad catalog degrades instead of
  crashing a handler.
"""

from __future__ import annotations

import gettext
import logging
import os
from contextvars import ContextVar, Token
from functools import lru_cache
from pathlib import Path

from babel.core import Locale
from babel.dates import format_date, format_datetime, format_time
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po
from babel.numbers import format_decimal, format_percent

from app.config import BASE_DIR, BOT_LANGUAGE

logger = logging.getLogger(__name__)

#: Flat catalog directory: ``locales/it.po`` and ``locales/it.mo``.
#: The nested ``<lang>/LC_MESSAGES/messages.mo`` layout is gettext's default,
#: but ``GNUTranslations`` accepts any path, so a flat layout is used instead.
LOCALES_DIR = BASE_DIR / "locales"

#: Languages a user may select. English is the source language, so it is
#: supported but has no catalog of its own.
SUPPORTED_LANGUAGES = ("en", "it")

#: Languages that actually ship a ``.po``/``.mo`` catalog. English is absent on
#: purpose: its msgids *are* the English text.
CATALOG_LANGUAGES = tuple(lang for lang in SUPPORTED_LANGUAGES if lang != "en")

#: Used when a language is unknown or unsupported.
FALLBACK_LANGUAGE = "en"


# --------------------------------------------------------------------------- #
# Language selection
# --------------------------------------------------------------------------- #
def _base(code: str | None) -> str | None:
    """Reduce a locale code to its primary subtag, if it is supported.

    ``"it-IT"``, ``"it_IT"`` and ``"IT"`` all become ``"it"``. Anything not in
    :data:`SUPPORTED_LANGUAGES` becomes ``None``.
    """
    if not code:
        return None
    primary = code.replace("_", "-").split("-", 1)[0].strip().lower()
    return primary if primary in SUPPORTED_LANGUAGES else None


#: Language used when a message has no user context (admin alerts, heartbeat).
DEFAULT_LANGUAGE = _base(BOT_LANGUAGE) or FALLBACK_LANGUAGE

_current_language: ContextVar[str | None] = ContextVar(
    "etichetter_language", default=None
)


def normalize_language(code: str | None) -> str:
    """Map a Telegram ``language_code`` to a supported language."""
    return _base(code) or DEFAULT_LANGUAGE


def get_language() -> str:
    """Language of the message being built right now."""
    return _current_language.get() or DEFAULT_LANGUAGE


def set_language(language: str) -> Token:
    """Set the language for the current context; returns a reset token."""
    return _current_language.set(normalize_language(language))


def reset_language(token: Token) -> None:
    """Undo a previous :func:`set_language`."""
    _current_language.reset(token)


async def set_language_from_update(update, context) -> None:
    """``TypeHandler`` callback: adopt the sender's Telegram UI language.

    Registered in handler group ``-1`` so it runs before every other handler.
    It does not raise ``ApplicationHandlerStop``, so normal handling continues.
    """
    user = getattr(update, "effective_user", None)
    code = getattr(user, "language_code", None) if user is not None else None
    set_language(normalize_language(code))


# --------------------------------------------------------------------------- #
# Catalog loading and compilation
# --------------------------------------------------------------------------- #
def _po_path(language: str) -> Path:
    return LOCALES_DIR / f"{language}.po"


def _mo_path(language: str) -> Path:
    return LOCALES_DIR / f"{language}.mo"


def ensure_compiled(language: str) -> bool:
    """Compile ``messages.po`` to ``messages.mo`` when missing or stale.

    Returns ``True`` when a compilation happened. Failures are logged and
    swallowed: the bot keeps running with English msgids.
    """
    po_path = _po_path(language)
    mo_path = _mo_path(language)
    if not po_path.is_file():
        return False

    try:
        if mo_path.is_file() and mo_path.stat().st_mtime >= po_path.stat().st_mtime:
            return False
    except OSError:
        pass

    try:
        with open(po_path, "rb") as po_file:
            catalog = read_po(po_file)
        mo_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = mo_path.with_suffix(".mo.tmp")
        with open(tmp_path, "wb") as mo_file:
            write_mo(mo_file, catalog)
        os.replace(tmp_path, mo_path)
        _catalog.cache_clear()
        logger.info("Compiled translation catalog %s", mo_path)
        return True
    except Exception:  # noqa: BLE001 - a bad catalog must not stop the bot
        logger.exception("Cannot compile %s; falling back to English", po_path)
        return False


def compile_catalogs() -> None:
    """Compile every shipped catalog. Called once at startup."""
    for language in CATALOG_LANGUAGES:
        ensure_compiled(language)


@lru_cache(maxsize=None)
def _catalog(language: str):
    """``gettext`` catalog for ``language``, compiling it first if needed.

    ``GNUTranslations`` reads a ``.mo`` file from any path, so the flat
    ``locales/<lang>.mo`` layout works without ``localedir``/``languages``
    lookup.

    English has no catalog: its msgids are already the English text, so a
    no-op translator is returned without touching the filesystem. Any other
    language without a usable ``.mo`` also degrades to English.
    """
    if language not in CATALOG_LANGUAGES:
        return gettext.NullTranslations()

    ensure_compiled(language)
    try:
        with open(_mo_path(language), "rb") as handle:
            return gettext.GNUTranslations(handle)
    except Exception:  # noqa: BLE001 - a bad catalog must not stop the bot
        logger.warning(
            "No usable catalog for %r; using English", language, exc_info=True
        )
        return gettext.NullTranslations()


# --------------------------------------------------------------------------- #
# Message rendering
# --------------------------------------------------------------------------- #
def _format(text: str, mapping: dict, fallback: str) -> str:
    """Apply ``%``-mapping, falling back to English on a broken translation."""
    if not mapping:
        return text
    try:
        return text % mapping
    except (KeyError, ValueError, TypeError):
        logger.warning(
            "Translation has invalid placeholders (%r); using English", text
        )
        try:
            return fallback % mapping
        except Exception:  # noqa: BLE001 - last resort
            return fallback


def _(msgid: str, **kwargs) -> str:
    """Translate ``msgid`` and interpolate ``kwargs`` with ``%``-mapping."""
    try:
        translated = _catalog(get_language()).gettext(msgid)
    except Exception:  # noqa: BLE001 - never let i18n break a handler
        logger.exception("gettext lookup failed for %r", msgid)
        translated = msgid
    return _format(translated, kwargs, msgid)


def ngettext(singular: str, plural: str, count: int, **kwargs) -> str:
    """Translate a plural pair for ``count`` and interpolate ``kwargs``.

    ``count`` is also exposed to the message as ``%(n)s``.
    """
    try:
        translated = _catalog(get_language()).ngettext(singular, plural, count)
    except Exception:  # noqa: BLE001
        logger.exception("gettext plural lookup failed for %r", singular)
        translated = singular if count == 1 else plural
    fallback = singular if count == 1 else plural
    return _format(translated, {"n": count, **kwargs}, fallback)


# --------------------------------------------------------------------------- #
# Locale-aware formatting (metric units only)
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=None)
def _locale(language: str) -> Locale:
    return Locale.parse(language)


def current_locale() -> Locale:
    """Babel ``Locale`` for the language in use."""
    return _locale(get_language())


def format_decimal_local(value: float, pattern: str = "#,##0.0") -> str:
    """Format a number with the locale's decimal separator.

    ``6.2`` becomes ``"6.2"`` in English and ``"6,2"`` in Italian. Western
    digits are forced so values stay copy-pasteable.
    """
    return format_decimal(
        value,
        format=pattern,
        locale=current_locale(),
        numbering_system="latn",
    )


def format_percent_local(value: float) -> str:
    """Format an already-scaled percentage (``33`` -> ``"33%"``)."""
    return format_percent(
        value / 100,
        format="#,##0%",
        locale=current_locale(),
        numbering_system="latn",
    )


def format_date_local(value, fmt: str = "short") -> str:
    return format_date(value, format=fmt, locale=current_locale())


def format_time_local(value, fmt: str = "short") -> str:
    return format_time(value, format=fmt, locale=current_locale())


def format_datetime_local(value, fmt: str = "short") -> str:
    return format_datetime(value, format=fmt, locale=current_locale())


def is_rtl() -> bool:
    """True when the current language is written right-to-left."""
    return current_locale().text_direction == "rtl"


def isolate(value: str) -> str:
    """Wrap a value in Unicode isolates when the language is RTL.

    Prevents a Latin value (an IP address, a number) from reordering the
    surrounding right-to-left text. A no-op for left-to-right languages.
    """
    if is_rtl():
        return "\u2068" + value + "\u2069"
    return value
