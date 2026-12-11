"""Tests for ``app/i18n.py`` and the translated message builders.

Two kinds of checks live here:

* behaviour - language selection, Italian rendering, locale-aware numbers and
  dates, catalog compilation;
* safety - a malicious or broken ``.po`` must never crash a handler, never
  reach into Python objects, and never inject Telegram markup.
"""

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from babel.messages.frontend import CommandLineInterface
from babel.messages.pofile import read_po

import app.i18n as i18n
from app.i18n import (
    _,
    ensure_compiled,
    format_date_local,
    format_datetime_local,
    format_decimal_local,
    format_percent_local,
    format_time_local,
    get_language,
    isolate,
    ngettext,
    normalize_language,
    set_language,
)
from app.status import format_duration
from app.stats import (
    format_paper,
    format_points,
    format_totals,
    format_type_breakdown,
    too_tall_message,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCALES_DIR = REPO_ROOT / "locales"
IT_PO = LOCALES_DIR / "it.po"


# --------------------------------------------------------------------------- #
# Language selection
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "code, expected",
    [
        ("it", "it"),
        ("it-IT", "it"),
        ("it_IT", "it"),
        ("IT", "it"),
        ("en", "en"),
        ("en-US", "en"),
        ("fr", "en"),  # unsupported -> instance default (en in tests)
        ("de-DE", "en"),
        ("", "en"),
        (None, "en"),
    ],
)
def test_normalize_language(code, expected):
    """Telegram sends ``it-IT``; the catalog is keyed by ``it``."""
    assert normalize_language(code) == expected


def test_default_language_is_english():
    """With no context set, messages are English."""
    assert get_language() == "en"


def test_set_language_switches_and_resets():
    """``set_language`` returns a token that restores the previous language."""
    token = set_language("it")
    try:
        assert get_language() == "it"
    finally:
        i18n.reset_language(token)
    assert get_language() == "en"


async def test_set_language_from_update_reads_the_telegram_locale():
    """The group -1 handler adopts ``effective_user.language_code``."""

    class User:
        language_code = "it-IT"

    class Update:
        effective_user = User()

    token = set_language("en")
    try:
        await i18n.set_language_from_update(Update(), None)
        assert get_language() == "it"
    finally:
        i18n.reset_language(token)


async def test_set_language_from_update_tolerates_a_missing_user():
    """A channel post has no ``effective_user``; it must not raise."""

    class Update:
        effective_user = None

    await i18n.set_language_from_update(Update(), None)


# --------------------------------------------------------------------------- #
# Message rendering
# --------------------------------------------------------------------------- #
def test_english_is_the_identity():
    """English is the source language: no catalog, msgid returned as-is."""
    assert _("Unauthorized user.") == "Unauthorized user."


def test_english_never_looks_for_a_catalog(caplog):
    """English has no ``.mo``; asking for it must not warn or touch the disk."""
    with caplog.at_level("WARNING"):
        assert _("Unauthorized user.") == "Unauthorized user."

    assert "No usable catalog" not in caplog.text


def test_english_is_not_a_catalog_language():
    """``en`` is selectable but ships no catalog; ``it`` does."""
    assert "en" in i18n.SUPPORTED_LANGUAGES
    assert "en" not in i18n.CATALOG_LANGUAGES
    assert "it" in i18n.CATALOG_LANGUAGES


def test_italian_translation_is_used():
    token = set_language("it")
    try:
        assert _("Unauthorized user.") == "Utente non autorizzato."
    finally:
        i18n.reset_language(token)


def test_placeholders_are_interpolated():
    token = set_language("it")
    try:
        assert _("Private: %(ip)s", ip="10.0.0.1") == "Privato: 10.0.0.1"
    finally:
        i18n.reset_language(token)


def test_ngettext_picks_the_italian_plural_form():
    token = set_language("it")
    try:
        assert ngettext("%(n)s day", "%(n)s days", 1, n="1") == "1 giorno"
        assert ngettext("%(n)s day", "%(n)s days", 3, n="3") == "3 giorni"
    finally:
        i18n.reset_language(token)


def test_ngettext_english_plural_form():
    assert ngettext("%(n)s day", "%(n)s days", 1, n="1") == "1 day"
    assert ngettext("%(n)s day", "%(n)s days", 3, n="3") == "3 days"


# --------------------------------------------------------------------------- #
# Locale-aware numbers (metric units only)
# --------------------------------------------------------------------------- #
def test_decimal_separator_follows_the_locale():
    assert format_decimal_local(6.2, "#,##0.0") == "6.2"
    token = set_language("it")
    try:
        assert format_decimal_local(6.2, "#,##0.0") == "6,2"
    finally:
        i18n.reset_language(token)


def test_percent_is_identical_in_both_languages():
    assert format_percent_local(33) == "33%"
    token = set_language("it")
    try:
        assert format_percent_local(33) == "33%"
    finally:
        i18n.reset_language(token)


def test_format_paper_keeps_metric_units():
    """Units never change: only the decimal separator does."""
    assert format_paper(62.0) == "6.2 cm"
    assert format_paper(2430.0) == "2.43 m"
    token = set_language("it")
    try:
        assert format_paper(62.0) == "6,2 cm"
        assert format_paper(2430.0) == "2,43 m"
    finally:
        i18n.reset_language(token)


def test_format_points_translates_the_unit_suffix():
    """``pts`` is a word, so Italian uses ``p.ti``."""
    assert format_points(13.0) == "13.0 pts"
    token = set_language("it")
    try:
        assert format_points(13.0) == "13,0 p.ti"
    finally:
        i18n.reset_language(token)


def test_format_type_breakdown_in_italian():
    assert format_type_breakdown(3, 6) == "text 33% (3) / photos 67% (6)"
    token = set_language("it")
    try:
        assert format_type_breakdown(3, 6) == "testi 33% (3) / foto 67% (6)"
    finally:
        i18n.reset_language(token)


def test_format_totals_in_italian():
    token = set_language("it")
    try:
        assert (
            format_totals(53, 2430.0, 12)
            == "2,43 m di carta in 53 etichette per 12 partecipanti"
        )
    finally:
        i18n.reset_language(token)


def test_too_tall_message_in_italian():
    token = set_language("it")
    try:
        message = too_tall_message(186.0)
    finally:
        i18n.reset_language(token)

    assert "Etichetta troppo alta" in message
    assert "3,0×" in message
    assert "2,5×" in message


def test_format_duration_in_italian():
    token = set_language("it")
    try:
        assert (
            format_duration(timedelta(days=2, hours=3, minutes=15))
            == "2 giorni, 3 ore, 15 minuti"
        )
        assert format_duration(timedelta(seconds=30)) == "meno di un minuto"
    finally:
        i18n.reset_language(token)


# --------------------------------------------------------------------------- #
# Locale-aware dates and times
# --------------------------------------------------------------------------- #
def test_dates_and_times_follow_the_locale():
    """Italian uses day/month order and a 24-hour clock."""
    moment = datetime(2026, 12, 11, 14, 30, tzinfo=timezone.utc)

    assert format_date_local(moment) == "12/11/26"
    # CLDR separates the time from AM/PM with a narrow no-break space.
    assert format_time_local(moment) == "2:30\u202fPM"

    token = set_language("it")
    try:
        assert format_date_local(moment) == "11/12/26"
        assert format_time_local(moment) == "14:30"
        assert format_datetime_local(moment) == "11/12/26, 14:30"
    finally:
        i18n.reset_language(token)


# --------------------------------------------------------------------------- #
# Right-to-left support
# --------------------------------------------------------------------------- #
def test_isolate_is_a_no_op_for_left_to_right_languages():
    assert isolate("10.0.0.1") == "10.0.0.1"


def test_isolate_wraps_values_for_right_to_left_languages(monkeypatch):
    """Arabic is not shipped yet, but the helper must be ready for it."""
    monkeypatch.setattr(i18n, "is_rtl", lambda: True)

    assert isolate("10.0.0.1") == "\u206810.0.0.1\u2069"


# --------------------------------------------------------------------------- #
# Security: a hostile or broken catalog must not be exploitable
# --------------------------------------------------------------------------- #
def test_format_string_syntax_is_never_evaluated(monkeypatch):
    """``str.format`` attacks (``{0.__class__}``) are inert with ``%``-mapping."""
    monkeypatch.setattr(
        i18n, "_catalog", lambda language: _FakeCatalog("{0.__class__} %(x)s")
    )

    assert _("... %(x)s", x="value") == "{0.__class__} value"


def test_a_missing_placeholder_falls_back_to_english(monkeypatch, caplog):
    """A translator typo degrades to English instead of raising."""
    monkeypatch.setattr(
        i18n, "_catalog", lambda language: _FakeCatalog("Nessun %(sbagliato)s")
    )

    with caplog.at_level("WARNING"):
        assert _("No %(right)s", right="x") == "No x"

    assert "invalid placeholders" in caplog.text


def test_a_stray_percent_falls_back_to_english(monkeypatch):
    """An unescaped ``%`` in a translation must not raise."""
    monkeypatch.setattr(i18n, "_catalog", lambda language: _FakeCatalog("100% %(x)s"))

    assert _("100%% %(x)s", x="ok") == "100% ok"


def test_a_broken_catalog_lookup_does_not_raise(monkeypatch):
    """Even a catalog that throws on lookup leaves the handler working."""

    class Exploding:
        def gettext(self, msgid):
            raise RuntimeError("boom")

        def ngettext(self, singular, plural, n):
            raise RuntimeError("boom")

    monkeypatch.setattr(i18n, "_catalog", lambda language: Exploding())

    assert _("Unauthorized user.") == "Unauthorized user."
    assert ngettext("%(n)s day", "%(n)s days", 2, n="2") == "2 days"


class _FakeCatalog:
    """Minimal stand-in for a ``gettext`` catalog."""

    def __init__(self, translated: str):
        self._translated = translated

    def gettext(self, msgid: str) -> str:
        return self._translated

    def ngettext(self, singular: str, plural: str, n: int) -> str:
        return self._translated


def test_translations_are_only_called_with_literal_msgids():
    """``_()`` must never receive a variable: that would be a format-string hole.

    A translated string is data, not a template chosen at run time. Scanning the
    AST catches a future refactor that passes a computed msgid. ``app/i18n.py``
    itself is skipped: it *defines* the helpers and legitimately forwards a
    parameter.
    """
    offenders: list[str] = []
    for path in sorted((REPO_ROOT / "app").glob("*.py")):
        if path.name == "i18n.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if name not in ("_", "ngettext"):
                continue
            if not node.args:
                continue
            first = node.args[0]
            if not isinstance(first, ast.Constant) or not isinstance(first.value, str):
                offenders.append(f"{path.name}:{node.lineno}")

    assert not offenders, f"non-literal msgid passed to _(): {offenders}"


# --------------------------------------------------------------------------- #
# Catalog integrity
# --------------------------------------------------------------------------- #
def _extract_msgids(tmp_path: Path) -> set[str]:
    """Re-extract msgids from the source, exactly as the Makefile does."""
    pot = tmp_path / "messages.pot"
    CommandLineInterface().run(
        [
            "pybabel",
            "extract",
            "-F",
            str(REPO_ROOT / "babel.cfg"),
            "-k",
            "_",
            "-k",
            "ngettext:1,2",
            "-o",
            str(pot),
            str(REPO_ROOT / "app"),
            str(REPO_ROOT / "bot.py"),
        ]
    )
    with open(pot, "rb") as handle:
        return {_ids(m)[0] for m in read_po(handle) if m.id}


def _placeholders(text: str) -> set[str]:
    """Named ``%(name)s`` placeholders in a message."""
    import re

    return set(re.findall(r"%\((\w+)\)", text))


def _ids(message) -> tuple[str, str | None]:
    """``(singular, plural)`` msgids; Babel stores plurals as a tuple."""
    if isinstance(message.id, tuple):
        return message.id[0], message.id[1]
    return message.id, None


def _strings(message) -> list[str]:
    """Translations as a list, whether singular or plural."""
    if isinstance(message.string, tuple):
        return list(message.string)
    return [message.string]


def test_every_source_string_is_in_the_italian_catalog(tmp_path):
    """A new English string must be added to ``it.po`` in the same change."""
    extracted = _extract_msgids(tmp_path)
    with open(IT_PO, "rb") as handle:
        catalog = read_po(handle)

    missing = extracted - {_ids(m)[0] for m in catalog if m.id}
    assert not missing, f"missing from it.po: {sorted(missing)}"


def test_every_italian_entry_is_translated_and_not_fuzzy():
    with open(IT_PO, "rb") as handle:
        catalog = read_po(handle)

    untranslated = []
    fuzzy = []
    for message in catalog:
        if not message.id:
            continue
        if message.fuzzy:
            fuzzy.append(_ids(message)[0])
        if any(not s for s in _strings(message)):
            untranslated.append(_ids(message)[0])

    assert not untranslated, f"untranslated: {untranslated}"
    assert not fuzzy, f"fuzzy: {fuzzy}"


def test_italian_placeholders_match_the_english_ones():
    """A translation may not invent or drop a placeholder."""
    with open(IT_PO, "rb") as handle:
        catalog = read_po(handle)

    problems = []
    for message in catalog:
        if not message.id:
            continue
        singular, plural = _ids(message)
        expected = _placeholders(singular) | _placeholders(plural or "")
        for translated in _strings(message):
            actual = _placeholders(translated)
            if actual != expected:
                problems.append((singular, expected, actual))

    assert not problems, f"placeholder mismatch: {problems}"


def test_italian_plural_forms_match_the_locale_rule():
    """Italian has two plural forms, like English."""
    with open(IT_PO, "rb") as handle:
        catalog = read_po(handle)

    for message in catalog:
        if not message.id:
            continue
        _, plural = _ids(message)
        if plural is None:
            continue
        assert len(_strings(message)) == 2, _ids(message)[0]


def test_catalogs_contain_no_imperial_units():
    """The bot is metric-only: no inches, feet, ounces or pounds."""
    imperial = (" inch", " inches", " ft", " feet", " oz", " ounce", " lb", " pound")
    for po_path in LOCALES_DIR.glob("*.po"):
        text = po_path.read_text(encoding="utf-8").lower()
        for token in imperial:
            assert token not in text, f"{po_path.name} contains {token!r}"


# --------------------------------------------------------------------------- #
# Catalog compilation
# --------------------------------------------------------------------------- #
def test_ensure_compiled_creates_a_mo_file(tmp_path, monkeypatch):
    """A missing ``.mo`` is generated from the ``.po``."""
    monkeypatch.setattr(i18n, "LOCALES_DIR", tmp_path)
    (tmp_path / "it.po").write_text(
        'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=utf-8\\n"\n\n'
        'msgid "Hello"\nmsgstr "Ciao"\n',
        encoding="utf-8",
    )

    assert ensure_compiled("it") is True
    assert (tmp_path / "it.mo").is_file()


def test_ensure_compiled_is_a_no_op_when_up_to_date(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "LOCALES_DIR", tmp_path)
    (tmp_path / "it.po").write_text(
        'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=utf-8\\n"\n\n'
        'msgid "Hello"\nmsgstr "Ciao"\n',
        encoding="utf-8",
    )

    assert ensure_compiled("it") is True
    assert ensure_compiled("it") is False


def test_ensure_compiled_ignores_a_missing_po(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "LOCALES_DIR", tmp_path)

    assert ensure_compiled("it") is False


def test_a_broken_po_does_not_stop_the_bot(tmp_path, monkeypatch, caplog):
    """A malformed catalog is logged and English is used instead."""
    monkeypatch.setattr(i18n, "LOCALES_DIR", tmp_path)
    # A msgid with a placeholder that the translation renames: Babel parses the
    # file, but rendering raises KeyError and must fall back to English.
    (tmp_path / "it.po").write_text(
        'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=utf-8\\n"\n\n'
        'msgid "Hello %(name)s"\nmsgstr "Ciao %(nome)s"\n',
        encoding="utf-8",
    )

    # Compilation itself succeeds; the failure surfaces at render time and is
    # handled by _format(), which falls back to English.
    assert ensure_compiled("it") is True

    token = set_language("it")
    try:
        with caplog.at_level("WARNING"):
            assert _("Hello %(name)s", name="Mario") == "Hello Mario"
        assert "invalid placeholders" in caplog.text
    finally:
        i18n.reset_language(token)
