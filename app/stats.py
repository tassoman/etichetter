"""Print statistics stored in a small SQLite database.

Every successful print is recorded as one row in ``prints``. Rows are tagged
with the *roll* they belong to, so a roll can be closed without rewriting
history: ``/newroll`` only stamps ``ended_at`` on the open roll and opens the
next one.

Three views are built on top of the same data:

* ``/today``  - the current calendar day (``STATS_TIMEZONE``)
* ``/stats``  - everything since the beginning
* ``/roll``   - the current roll, compared with the previous one and with the
  average of all closed rolls

Nothing here imports Telegram: the module is pure logic plus SQLite, which
keeps it fully unit-testable.
"""

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from zoneinfo import ZoneInfo

from PIL import Image as PILImage

from app.config import LABEL_SIZE, STATS_DB_FILE, STATS_TIMEZONE, TARGET_WIDTH
from app.i18n import _, format_decimal_local, format_percent_local, ngettext

logger = logging.getLogger(__name__)

#: Physical width of a label in millimetres (the roll is 62 mm wide).
LABEL_WIDTH_MM = float(LABEL_SIZE)

#: Millimetres per pixel, derived from the raster width used for printing.
MM_PER_PX = LABEL_WIDTH_MM / TARGET_WIDTH

#: A label shorter than half its width is treated as half-width for scoring,
#: so a very short sticker cannot earn an unbounded number of points.
MIN_RATIO = 0.5

#: A label taller than 2.5x its width is treated as 2.5x, which caps the
#: penalty at -20 points.
MAX_RATIO = 2.5

#: Points lost per unit of height ratio above a square label.
POINTS_SLOPE = 20

#: Sentinel bounds used by the all-time queries.
_ALL_START = "0001-01-01T00:00:00+00:00"
_ALL_END = "9999-12-31T23:59:59+00:00"

_MEDALS = ("🥇", "🥈", "🥉")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS prints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    width_mm REAL NOT NULL,
    height_mm REAL NOT NULL,
    mode TEXT NOT NULL,
    points REAL NOT NULL,
    roll_id INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_prints_created_at ON prints(created_at);
CREATE INDEX IF NOT EXISTS idx_prints_user_created ON prints(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_prints_roll ON prints(roll_id);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    display_name TEXT,
    username TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rolls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at TEXT
);
"""


# --------------------------------------------------------------------------- #
# Time helpers
# --------------------------------------------------------------------------- #
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    """Store every timestamp as UTC ISO-8601 so string comparison is a range."""
    return value.astimezone(timezone.utc).isoformat()


def _tz():
    """Timezone used to decide where a day starts.

    ``STATS_TIMEZONE`` wins when set; otherwise the server's local timezone is
    used, which is what an operator running the bot on their own machine wants.
    """
    if not STATS_TIMEZONE:
        return datetime.now().astimezone().tzinfo
    return ZoneInfo(STATS_TIMEZONE)


def day_bounds(now: datetime | None = None) -> tuple[str, str]:
    """Half-open ``[start, end)`` UTC range covering "today"."""
    moment = (now or _now()).astimezone(_tz())
    start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return _iso(start), _iso(start + timedelta(days=1))


# --------------------------------------------------------------------------- #
# Database plumbing
# --------------------------------------------------------------------------- #
def _connect() -> sqlite3.Connection:
    STATS_DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(STATS_DB_FILE)
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


@contextmanager
def _db():
    """Open a connection, commit on success, always close."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(conn: sqlite3.Connection | None = None) -> None:
    """Create the schema if needed and make sure one roll is open.

    Safe to call repeatedly: every statement is ``IF NOT EXISTS`` and the seed
    only runs when the ``rolls`` table is empty.
    """
    own = conn is None
    if own:
        STATS_DB_FILE.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(STATS_DB_FILE)
        conn.row_factory = sqlite3.Row
    try:
        conn.executescript(_SCHEMA)
        row = conn.execute("SELECT COUNT(*) AS n FROM rolls").fetchone()
        if row["n"] == 0:
            conn.execute(
                "INSERT INTO rolls (started_at) VALUES (?)", (_iso(_now()),)
            )
        conn.commit()
    finally:
        if own:
            conn.close()


def _open_roll_id(conn: sqlite3.Connection) -> int:
    """Return the id of the open roll, creating one if somehow missing."""
    row = conn.execute(
        "SELECT id FROM rolls WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is not None:
        return row["id"]
    cursor = conn.execute("INSERT INTO rolls (started_at) VALUES (?)", (_iso(_now()),))
    return cursor.lastrowid


# --------------------------------------------------------------------------- #
# Measurement and scoring
# --------------------------------------------------------------------------- #
def label_height_mm(png_bytes: bytes) -> float:
    """Height in millimetres of a processed label image.

    The width is fixed at ``LABEL_SIZE`` mm by the image processor, so the
    height follows from the pixel aspect ratio.
    """
    with PILImage.open(BytesIO(png_bytes)) as image:
        return round(image.height * MM_PER_PX, 2)


def points_for(height_mm: float) -> float:
    """Score one print.

    A square label (height == width) is worth 10 points. Saving paper is
    rewarded, wasting it is penalised::

        ratio  = min(2.5, max(0.5, height_mm / 62))
        points = 10 - (ratio - 1) * 20

    So 31 mm -> 20.0, 62 mm -> 10.0, 124 mm -> -10.0, 155 mm and taller -> -20.0.
    Negative scores are kept: they are part of the ranking.
    """
    ratio = min(MAX_RATIO, max(MIN_RATIO, height_mm / LABEL_WIDTH_MM))
    return round(10 - (ratio - 1) * POINTS_SLOPE, 1)


def label_ratio(height_mm: float) -> float:
    """Height relative to the label width: 1.0 is a square label."""
    return height_mm / LABEL_WIDTH_MM


def is_too_tall(height_mm: float) -> bool:
    """True when a label exceeds the maximum allowed height ratio."""
    return label_ratio(height_mm) > MAX_RATIO


def too_tall_message(height_mm: float) -> str:
    """Explain why a label was refused, with the numbers involved."""
    return _(
        "🚫 Label too tall: %(height)s mm is %(ratio)s× the %(width)s mm width. "
        "The maximum is %(max)s× (%(limit)s mm).",
        height=format_decimal_local(height_mm, "#,##0"),
        ratio=format_decimal_local(label_ratio(height_mm), "#,##0.0"),
        width=format_decimal_local(LABEL_WIDTH_MM, "#,##0"),
        max=format_decimal_local(MAX_RATIO, "#,##0.0"),
        limit=format_decimal_local(LABEL_WIDTH_MM * MAX_RATIO, "#,##0"),
    )


# --------------------------------------------------------------------------- #
# Writing
# --------------------------------------------------------------------------- #
def record_print(
    user_id: int,
    display_name: str | None,
    username: str | None,
    height_mm: float,
    mode: str,
    created_at: datetime | None = None,
) -> int:
    """Store one print and refresh the display name of the user.

    Identity is always ``user_id``; the name is a display-only snapshot because
    Telegram names change.
    """
    if mode not in ("text", "photo"):
        raise ValueError("mode must be 'text' or 'photo'")

    moment = created_at or _now()
    stamp = _iso(moment)
    points = points_for(height_mm)

    with _db() as conn:
        roll_id = _open_roll_id(conn)
        cursor = conn.execute(
            "INSERT INTO prints"
            " (user_id, created_at, width_mm, height_mm, mode, points, roll_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, stamp, LABEL_WIDTH_MM, height_mm, mode, points, roll_id),
        )
        conn.execute(
            "INSERT INTO users (user_id, display_name, username, updated_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET"
            " display_name = excluded.display_name,"
            " username = excluded.username,"
            " updated_at = excluded.updated_at",
            (user_id, display_name, username, stamp),
        )
        return cursor.lastrowid


def start_new_roll() -> tuple[int, int] | None:
    """Close the open roll and open the next one.

    Returns ``(closed_roll_id, new_roll_id)``, or ``None`` when the current roll
    has no prints. Refusing keeps the numbering gap-free.
    """
    with _db() as conn:
        roll_id = _open_roll_id(conn)
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM prints WHERE roll_id = ?", (roll_id,)
        ).fetchone()
        if row["n"] == 0:
            return None

        stamp = _iso(_now())
        conn.execute(
            "UPDATE rolls SET ended_at = ? WHERE id = ?", (stamp, roll_id)
        )
        cursor = conn.execute(
            "INSERT INTO rolls (started_at) VALUES (?)", (stamp,)
        )
        return roll_id, cursor.lastrowid


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #
def current_roll_id() -> int:
    with _db() as conn:
        return _open_roll_id(conn)


def previous_roll_id(roll_id: int) -> int | None:
    with _db() as conn:
        row = conn.execute(
            "SELECT id FROM rolls WHERE id < ? ORDER BY id DESC LIMIT 1", (roll_id,)
        ).fetchone()
    return row["id"] if row is not None else None


def roll_bounds(roll_id: int) -> tuple[str, str] | None:
    """``(started_at, ended_at)`` of a roll, with a sentinel for an open roll.

    This is informational only. Roll membership is always resolved through the
    ``roll_id`` column on ``prints``: a roll's ``started_at`` is stamped when the
    roll row is created, which can be a fraction of a millisecond *after* the
    first print of that roll, so a time range would miss it.
    """
    with _db() as conn:
        row = conn.execute(
            "SELECT started_at, ended_at FROM rolls WHERE id = ?", (roll_id,)
        ).fetchone()
    if row is None:
        return None
    return row["started_at"], row["ended_at"] or _ALL_END


def fetch_leaderboard(start: str, end: str) -> list[dict]:
    """Per-user aggregates, best first.

    Ordering: points, then number of prints, then less paper, then user id so
    the result is stable.
    """
    with _db() as conn:
        rows = conn.execute(
            """
            SELECT p.user_id AS user_id,
                   COALESCE(
                       NULLIF(u.display_name, ''),
                       '@' || NULLIF(u.username, ''),
                       CAST(p.user_id AS TEXT)
                   ) AS name,
                   COUNT(*) AS prints,
                   SUM(p.height_mm) AS total_mm,
                   SUM(p.points) AS points
            FROM prints p
            LEFT JOIN users u ON u.user_id = p.user_id
            WHERE p.created_at >= ? AND p.created_at < ?
            GROUP BY p.user_id
            ORDER BY points DESC, prints DESC, total_mm ASC, p.user_id ASC
            """,
            (start, end),
        ).fetchall()
    return [dict(row) for row in rows]


def fetch_totals(start: str, end: str) -> tuple[int, float, int]:
    """``(prints, total_mm, participants)`` for a range."""
    with _db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS prints,"
            " COALESCE(SUM(height_mm), 0) AS total_mm,"
            " COUNT(DISTINCT user_id) AS participants"
            " FROM prints WHERE created_at >= ? AND created_at < ?",
            (start, end),
        ).fetchone()
    return row["prints"], row["total_mm"], row["participants"]


def fetch_type_counts(start: str, end: str) -> tuple[int, int]:
    """``(text_count, photo_count)`` for a range."""
    with _db() as conn:
        rows = conn.execute(
            "SELECT mode, COUNT(*) AS n FROM prints"
            " WHERE created_at >= ? AND created_at < ? GROUP BY mode",
            (start, end),
        ).fetchall()
    counts = {row["mode"]: row["n"] for row in rows}
    return counts.get("text", 0), counts.get("photo", 0)


def fetch_roll_totals(roll_id: int) -> tuple[int, float, int]:
    """``(prints, total_mm, participants)`` for one roll."""
    with _db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS prints,"
            " COALESCE(SUM(height_mm), 0) AS total_mm,"
            " COUNT(DISTINCT user_id) AS participants"
            " FROM prints WHERE roll_id = ?",
            (roll_id,),
        ).fetchone()
    return row["prints"], row["total_mm"], row["participants"]


def fetch_roll_type_counts(roll_id: int) -> tuple[int, int]:
    """``(text_count, photo_count)`` for one roll."""
    with _db() as conn:
        rows = conn.execute(
            "SELECT mode, COUNT(*) AS n FROM prints"
            " WHERE roll_id = ? GROUP BY mode",
            (roll_id,),
        ).fetchall()
    counts = {row["mode"]: row["n"] for row in rows}
    return counts.get("text", 0), counts.get("photo", 0)


def average_closed_rolls() -> tuple[float, float, float] | None:
    """Average ``(prints, total_mm, participants)`` over closed rolls.

    The open roll is excluded: it is still growing, so including it would drag
    the average down. Returns ``None`` when no roll has been closed yet.
    """
    with _db() as conn:
        rows = conn.execute(
            """
            SELECT r.id AS roll_id,
                   COUNT(p.id) AS prints,
                   COALESCE(SUM(p.height_mm), 0) AS total_mm,
                   COUNT(DISTINCT p.user_id) AS participants
            FROM rolls r
            LEFT JOIN prints p ON p.roll_id = r.id
            WHERE r.ended_at IS NOT NULL
            GROUP BY r.id
            """
        ).fetchall()

    if not rows:
        return None

    count = len(rows)
    return (
        sum(row["prints"] for row in rows) / count,
        sum(row["total_mm"] for row in rows) / count,
        sum(row["participants"] for row in rows) / count,
    )


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #
def format_paper(mm: float) -> str:
    """Centimetres below one metre, metres above it.

    Units are metric and never converted: only the number follows the locale's
    decimal separator (``6.2 cm`` in English, ``6,2 cm`` in Italian).
    """
    if mm >= 1000:
        return _("%(value)s m", value=format_decimal_local(mm / 1000, "#,##0.00"))
    return _("%(value)s cm", value=format_decimal_local(mm / 10, "#,##0.0"))


def format_points(points: float) -> str:
    return _(
        "%(points)s pts", points=format_decimal_local(points, "#,##0.0")
    )


def _format_count(value: float) -> str:
    rounded = round(value, 1)
    if rounded == int(rounded):
        return format_decimal_local(int(rounded), "#,##0")
    return format_decimal_local(rounded, "#,##0.0")


def format_type_breakdown(text_count: int, photo_count: int) -> str:
    """``text 33% (3) / photos 67% (6)``."""
    total = text_count + photo_count
    if total == 0:
        return _("text 0% (0) / photos 0% (0)")
    text_pct = round(text_count * 100 / total)
    photo_pct = 100 - text_pct
    return _(
        "text %(text_pct)s (%(text_n)s) / photos %(photo_pct)s (%(photo_n)s)",
        text_pct=format_percent_local(text_pct),
        text_n=format_decimal_local(text_count, "#,##0"),
        photo_pct=format_percent_local(photo_pct),
        photo_n=format_decimal_local(photo_count, "#,##0"),
    )


def format_podium(rows: list[dict]) -> str:
    """Medal lines for up to three participants."""
    return "\n".join(
        f"{medal} {row['name']} ({format_points(row['points'])})"
        for medal, row in zip(_MEDALS, rows[:3])
    )


def format_totals(prints: float, total_mm: float, participants: float) -> str:
    """``2.43 m of paper in 53 stickers for 12 participants``."""
    sticker_word = ngettext("sticker", "stickers", round(prints, 1))
    people_word = ngettext("participant", "participants", round(participants, 1))
    return _(
        "%(paper)s of paper in %(prints)s %(stickers)s for %(participants)s %(people)s",
        paper=format_paper(total_mm),
        prints=_format_count(prints),
        stickers=sticker_word,
        participants=_format_count(participants),
        people=people_word,
    )


def format_paper_delta(current_mm: float, reference_mm: float) -> str:
    delta = current_mm - reference_mm
    sign = "+" if delta >= 0 else "−"
    magnitude = abs(delta)
    if magnitude >= 1000:
        return _(
            "%(sign)s%(value)s m",
            sign=sign,
            value=format_decimal_local(magnitude / 1000, "#,##0.00"),
        )
    return _(
        "%(sign)s%(value)s cm",
        sign=sign,
        value=format_decimal_local(magnitude / 10, "#,##0.0"),
    )


def format_count_delta(current: float, reference: float, kind: str) -> str:
    """Signed change in a count, e.g. ``+2 stickers``.

    ``kind`` is ``"sticker"`` or ``"participant"``. The words are looked up
    here with literal msgids so a translated string is never used as a
    template chosen at run time.
    """
    delta = current - reference
    sign = "+" if delta >= 0 else "−"
    magnitude = round(abs(delta), 1)
    if kind == "sticker":
        word = ngettext("sticker", "stickers", magnitude)
    else:
        word = ngettext("participant", "participants", magnitude)
    return _(
        "%(sign)s%(count)s %(word)s",
        sign=sign,
        count=_format_count(magnitude),
        word=word,
    )


# --------------------------------------------------------------------------- #
# Message builders
# --------------------------------------------------------------------------- #
def build_today_text() -> str:
    start, end = day_bounds()
    prints, total_mm, participants = fetch_totals(start, end)
    if prints == 0:
        return _("No prints today yet.")

    rows = fetch_leaderboard(start, end)
    text_count, photo_count = fetch_type_counts(start, end)
    return "\n".join(
        [
            format_podium(rows),
            "",
            _("Today totals: %(totals)s", totals=format_totals(prints, total_mm, participants)),
            format_type_breakdown(text_count, photo_count),
        ]
    )


def build_overall_text() -> str:
    prints, total_mm, participants = fetch_totals(_ALL_START, _ALL_END)
    if prints == 0:
        return _("No prints yet.")

    rows = fetch_leaderboard(_ALL_START, _ALL_END)
    text_count, photo_count = fetch_type_counts(_ALL_START, _ALL_END)
    return "\n".join(
        [
            _("📊 All-time stats"),
            "",
            format_podium(rows),
            "",
            _("All-time totals: %(totals)s", totals=format_totals(prints, total_mm, participants)),
            format_type_breakdown(text_count, photo_count),
        ]
    )


def build_roll_text() -> str:
    roll_id = current_roll_id()
    prints, total_mm, participants = fetch_roll_totals(roll_id)
    text_count, photo_count = fetch_roll_type_counts(roll_id)

    lines = [
        _("🧻 Roll #%(id)s", id=roll_id),
        "",
        _("This roll: %(totals)s", totals=format_totals(prints, total_mm, participants)),
        format_type_breakdown(text_count, photo_count),
    ]

    previous_id = previous_roll_id(roll_id)
    if previous_id is not None:
        prev_prints, prev_mm, prev_participants = fetch_roll_totals(previous_id)
        lines += [
            "",
            _(
                "Previous roll (#%(id)s): %(totals)s",
                id=previous_id,
                totals=format_totals(prev_prints, prev_mm, prev_participants),
            ),
            _(
                "vs previous: %(deltas)s",
                deltas=", ".join(
                    [
                        format_count_delta(prints, prev_prints, "sticker"),
                        format_paper_delta(total_mm, prev_mm),
                        format_count_delta(participants, prev_participants, "participant"),
                    ]
                ),
            ),
        ]

    averages = average_closed_rolls()
    if averages is not None:
        avg_prints, avg_mm, avg_participants = averages
        lines += [
            "",
            _("Average roll: %(totals)s", totals=format_totals(avg_prints, avg_mm, avg_participants)),
            _(
                "vs average: %(deltas)s",
                deltas=", ".join(
                    [
                        format_count_delta(prints, avg_prints, "sticker"),
                        format_paper_delta(total_mm, avg_mm),
                        format_count_delta(participants, avg_participants, "participant"),
                    ]
                ),
            ),
        ]

    return "\n".join(lines)


def build_newroll_text() -> str:
    result = start_new_roll()
    if result is None:
        return _("⚠️ This roll has no prints yet. Nothing to close.")

    closed_id, new_id = result
    prints, total_mm, participants = fetch_roll_totals(closed_id)
    return _(
        "🔄 New roll started (Roll #%(new)s).\n\nRoll #%(closed)s closed: %(totals)s",
        new=new_id,
        closed=closed_id,
        totals=format_totals(prints, total_mm, participants),
    )
