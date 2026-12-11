"""Tests for ``app/config.py``.

``config.py`` is unusual: it runs as soon as it is imported and reads the
environment. To test it honestly we reload a fresh copy of the file for each
test, with a controlled environment, instead of importing the shared
``app.config`` module (which is already configured for the rest of the suite).
"""

import importlib.util
from pathlib import Path

import pytest

CONFIG_PATH = Path(__file__).resolve().parent.parent / "app" / "config.py"


def load_config(monkeypatch, **env):
    """Import a private, fresh copy of ``config.py`` with the given environment.

    Two things are isolated here:

    * an explicit list of variables is cleared, so leftovers from the suite
      environment cannot influence the result;
    * ``dotenv.load_dotenv`` is disabled, otherwise the real ``.env`` file in the
      repo would be read and any variable missing from the environment would be
      filled in from it.
    """
    # Disable .env loading: this test must not depend on the developer's file.
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)

    # Start from a clean slate for every variable the module looks at.
    for name in (
        "TELEGRAM_BOT_TOKEN",
        "LOG_LEVEL",
        "BOT_LANGUAGE",
        "ADMIN_TELEGRAM_USER",
        "ALLOWED_TELEGRAM_USERS",
        "BROTHER_QL_MODEL",
        "BROTHER_QL_BACKEND",
        "BROTHER_QL_PRINTER",
        "BROTHER_QL_LABEL",
        "BROTHER_QL_WIDTH",
        "STATS_DB_FILE",
        "STATS_TIMEZONE",
        "STATUS_STATE_FILE",
        "STATUS_HEARTBEAT_SECONDS",
        "STATUS_FAILURE_THRESHOLD",
        "PUBLIC_IP_URL",
        "PUBLIC_IP_FALLBACK_URL",
    ):
        monkeypatch.delenv(name, raising=False)

    for name, value in env.items():
        monkeypatch.setenv(name, value)

    # A unique module name keeps each load isolated from the others.
    spec = importlib.util.spec_from_file_location(
        f"_config_under_test_{id(env)}", CONFIG_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_missing_token_is_a_hard_error(monkeypatch):
    """The bot cannot start without a token, so importing must fail loudly."""
    with pytest.raises(KeyError):
        load_config(monkeypatch)


def test_defaults_when_only_token_is_set(monkeypatch):
    """Every optional setting should fall back to a sane default."""
    cfg = load_config(monkeypatch, TELEGRAM_BOT_TOKEN="abc")

    assert cfg.BOT_TOKEN == "abc"
    assert cfg.LOG_LEVEL == "INFO"
    assert cfg.BOT_LANGUAGE == "en"
    assert cfg.ADMIN_USER_ID is None
    assert cfg.ALLOWED_USERS == set()
    assert cfg.MODEL == "QL-550"
    assert cfg.BACKEND == "linux_kernel"
    assert cfg.PRINTER == "file:///dev/usb/lp0"
    assert cfg.LABEL_SIZE == "62"
    assert cfg.TARGET_WIDTH == 696
    assert cfg.STATS_TIMEZONE == ""
    assert cfg.STATUS_HEARTBEAT_SECONDS == 60
    assert cfg.STATUS_FAILURE_THRESHOLD == 2
    assert cfg.PUBLIC_IP_URL == "https://ipv4.myip.wtf/json"
    assert cfg.PUBLIC_IP_FALLBACK_URL == "https://myip.wtf/json"


def test_default_state_file_lives_in_repo(monkeypatch):
    """With no override, the state file sits in the project's ``state/`` folder."""
    cfg = load_config(monkeypatch, TELEGRAM_BOT_TOKEN="abc")

    assert cfg.STATUS_STATE_FILE.name == "bot_status.json"
    assert cfg.STATUS_STATE_FILE.parent.name == "state"


def test_default_stats_db_lives_in_repo(monkeypatch):
    """The statistics database defaults to ``state/stats.sqlite3``."""
    cfg = load_config(monkeypatch, TELEGRAM_BOT_TOKEN="abc")

    assert cfg.STATS_DB_FILE.name == "stats.sqlite3"
    assert cfg.STATS_DB_FILE.parent.name == "state"


def test_bot_language_can_be_set(monkeypatch):
    """BOT_LANGUAGE is passed through verbatim; validation happens in i18n."""
    cfg = load_config(monkeypatch, TELEGRAM_BOT_TOKEN="abc", BOT_LANGUAGE="it")

    assert cfg.BOT_LANGUAGE == "it"


def test_stats_db_can_be_overridden(monkeypatch):
    """An explicit STATS_DB_FILE is used as-is."""
    cfg = load_config(
        monkeypatch, TELEGRAM_BOT_TOKEN="abc", STATS_DB_FILE="/var/tmp/stats.db"
    )

    assert str(cfg.STATS_DB_FILE) == "/var/tmp/stats.db"


def test_stats_timezone_can_be_set(monkeypatch):
    """STATS_TIMEZONE is passed through verbatim."""
    cfg = load_config(
        monkeypatch, TELEGRAM_BOT_TOKEN="abc", STATS_TIMEZONE="Europe/Rome"
    )

    assert cfg.STATS_TIMEZONE == "Europe/Rome"


def test_state_file_can_be_overridden(monkeypatch):
    """An explicit STATUS_STATE_FILE is used as-is."""
    cfg = load_config(
        monkeypatch, TELEGRAM_BOT_TOKEN="abc", STATUS_STATE_FILE="/var/tmp/custom.json"
    )

    assert str(cfg.STATUS_STATE_FILE) == "/var/tmp/custom.json"


def test_admin_user_is_parsed_as_integer(monkeypatch):
    """ADMIN_TELEGRAM_USER arrives as text but must become an int."""
    cfg = load_config(monkeypatch, TELEGRAM_BOT_TOKEN="abc", ADMIN_TELEGRAM_USER="99")

    assert cfg.ADMIN_USER_ID == 99
    assert isinstance(cfg.ADMIN_USER_ID, int)


def test_allowed_users_empty_means_everyone(monkeypatch):
    """An empty allowlist must produce an empty set (meaning "no restriction")."""
    cfg = load_config(monkeypatch, TELEGRAM_BOT_TOKEN="abc", ALLOWED_TELEGRAM_USERS="")

    assert cfg.ALLOWED_USERS == set()


def test_allowed_users_splits_on_commas_and_ignores_blanks(monkeypatch):
    """Whitespace and stray commas must not break the list."""
    cfg = load_config(
        monkeypatch,
        TELEGRAM_BOT_TOKEN="abc",
        ALLOWED_TELEGRAM_USERS=" 11, 22 ,, 33 ",
    )

    assert cfg.ALLOWED_USERS == {11, 22, 33}


def test_numeric_settings_are_converted_to_int(monkeypatch):
    """Anything used in arithmetic must be an int, not a string."""
    cfg = load_config(
        monkeypatch,
        TELEGRAM_BOT_TOKEN="abc",
        BROTHER_QL_WIDTH="600",
        STATUS_HEARTBEAT_SECONDS="15",
        STATUS_FAILURE_THRESHOLD="5",
    )

    assert cfg.TARGET_WIDTH == 600
    assert cfg.STATUS_HEARTBEAT_SECONDS == 15
    assert cfg.STATUS_FAILURE_THRESHOLD == 5


def test_printer_settings_are_read(monkeypatch):
    """Printer identification settings come straight from the environment."""
    cfg = load_config(
        monkeypatch,
        TELEGRAM_BOT_TOKEN="abc",
        BROTHER_QL_MODEL="QL-820NWB",
        BROTHER_QL_BACKEND="pyusb",
        BROTHER_QL_PRINTER="usb://0x04f9:0x209b",
        BROTHER_QL_LABEL="29",
    )

    assert cfg.MODEL == "QL-820NWB"
    assert cfg.BACKEND == "pyusb"
    assert cfg.PRINTER == "usb://0x04f9:0x209b"
    assert cfg.LABEL_SIZE == "29"