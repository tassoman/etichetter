"""Shared setup for the whole test suite.

pytest loads this file *before* any test module, which lets us prepare the
environment before the application code is imported.

Why that matters: ``app/config.py`` does ``BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]``
at import time. Without a token in the environment, importing any module of the
app raises ``KeyError``. Setting dummy values here means the tests never depend
on your real ``.env`` file (``load_dotenv()`` does not overwrite variables that
are already set).
"""

import os

# --- Fake credentials, set BEFORE anything imports ``app.config`` -------------
# A real file must never be read during tests: these values take precedence.
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token-not-a-real-token")
os.environ.setdefault("ADMIN_TELEGRAM_USER", "4242")
os.environ.setdefault("ALLOWED_TELEGRAM_USERS", "")
os.environ.setdefault("LOG_LEVEL", "INFO")
# The suite asserts English output; pin the instance default explicitly so a
# developer's shell cannot change it.
os.environ.setdefault("BOT_LANGUAGE", "en")
# Keep the state file away from the real one even before a test overrides it.
os.environ.setdefault("STATUS_STATE_FILE", "/tmp/etichetter-test-status.json")

import pytest  # noqa: E402  (after the env setup on purpose)

from datetime import datetime, timezone  # noqa: E402


@pytest.fixture(autouse=True)
def _english_by_default():
    """Force every test to run in English, whatever the developer's shell says.

    ``app.i18n`` keeps the current language in a ``ContextVar``; a test that
    switches language must not leak into the next one.
    """
    import app.i18n as i18n

    token = i18n.set_language("en")
    try:
        yield
    finally:
        i18n.reset_language(token)


@pytest.fixture
def state_file(tmp_path, monkeypatch):
    """Point the status state file at a throwaway location.

    Returns the ``Path`` the code will read and write, so a test can inspect
    the file directly if it wants to.
    """
    import app.status as status

    path = tmp_path / "state" / "bot_status.json"
    monkeypatch.setattr(status, "STATUS_STATE_FILE", path)
    return path


@pytest.fixture
def audio_dir(tmp_path, monkeypatch):
    """Point the alert audio folder at an empty throwaway folder."""
    import app.alerts as alerts

    path = tmp_path / "audio"
    path.mkdir()
    monkeypatch.setattr(alerts, "AUDIO_DIR", path)
    return path


@pytest.fixture
def stats_db(tmp_path, monkeypatch):
    """Point the statistics database at a throwaway file.

    ``app.stats`` reads ``STATS_DB_FILE`` at import time, so the module global
    is what has to be patched (not ``app.config``).
    """
    import app.stats as stats

    path = tmp_path / "state" / "stats.sqlite3"
    monkeypatch.setattr(stats, "STATS_DB_FILE", path)
    return path


@pytest.fixture
def stats_tz(monkeypatch):
    """Pin the statistics timezone so day boundaries are predictable.

    Usage::

        def test_something(stats_tz):
            stats_tz("Europe/Rome")
    """

    def _pin(name: str) -> str:
        import app.stats as stats

        monkeypatch.setattr(stats, "STATS_TIMEZONE", name)
        return name

    return _pin


@pytest.fixture
def admin_id(monkeypatch):
    """Make a known user the admin and return their id."""
    import app.status as status

    monkeypatch.setattr(status, "ADMIN_USER_ID", 4242)
    return 4242


@pytest.fixture
def frozen_now(monkeypatch):
    """Freeze ``app.status._now()`` so time-based output is predictable.

    Usage::

        def test_something(frozen_now):
            frozen_now(datetime(2024, 1, 1, tzinfo=timezone.utc))
    """

    def _freeze(moment: datetime) -> datetime:
        import app.status as status

        monkeypatch.setattr(status, "_now", lambda: moment)
        return moment

    return _freeze


@pytest.fixture
def sample_png():
    """Return the bytes of a small real PNG image (white background, dark text).

    Used by the image and printer tests so they have something valid to open.
    """
    from io import BytesIO

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (200, 100), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 25, 160, 75], fill="black")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def magick_available():
    """Return True when the native ImageMagick library works.

    Wand is a thin Python wrapper around ImageMagick; if the native library is
    missing, image tests should be skipped rather than failed.

    Set ``ETICHETTER_REQUIRE_MAGICK=1`` to turn that skip into an error. CI does
    this: in CI the library is installed on purpose, so a missing library is a
    broken pipeline rather than a developer's laptop without ImageMagick.
    """
    try:
        from wand.image import Image as WandImage

        with WandImage(width=2, height=2):
            pass
    except Exception as error:  # noqa: BLE001 - any failure means "not usable"
        if os.getenv("ETICHETTER_REQUIRE_MAGICK") == "1":
            pytest.fail(
                "ETICHETTER_REQUIRE_MAGICK=1 but ImageMagick is not usable: "
                f"{error}"
            )
        return False
    return True


@pytest.fixture
def utc():
    """Shortcut for the ``timezone.utc`` tzinfo object."""
    return timezone