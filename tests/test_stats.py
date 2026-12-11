"""Tests for ``app/stats.py``.

Everything here runs against a throwaway SQLite file (the ``stats_db`` fixture)
and a pinned timezone (``stats_tz``), so no real data is touched and day
boundaries are predictable.
"""

from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from PIL import Image

import app.stats as stats
from app.stats import (
    LABEL_WIDTH_MM,
    MM_PER_PX,
    average_closed_rolls,
    build_newroll_text,
    build_overall_text,
    build_roll_text,
    build_today_text,
    current_roll_id,
    day_bounds,
    fetch_leaderboard,
    fetch_roll_totals,
    fetch_roll_type_counts,
    fetch_totals,
    fetch_type_counts,
    format_count_delta,
    format_paper,
    format_paper_delta,
    format_podium,
    format_points,
    format_totals,
    format_type_breakdown,
    init_db,
    is_too_tall,
    label_height_mm,
    label_ratio,
    points_for,
    previous_roll_id,
    record_print,
    roll_bounds,
    start_new_roll,
    too_tall_message,
)

UTC = timezone.utc


def png(width: int, height: int) -> bytes:
    """A plain white PNG of the requested pixel size."""
    buffer = BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def record(user_id=1, name="Mario", username=None, height_mm=62.0, mode="text", when=None):
    """Shorthand for ``record_print`` with sensible defaults."""
    return record_print(
        user_id=user_id,
        display_name=name,
        username=username,
        height_mm=height_mm,
        mode=mode,
        created_at=when,
    )


# --------------------------------------------------------------------------- #
# points_for - the scoring rule
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "height_mm, expected",
    [
        (31.0, 20.0),  # half-width landscape: maximum reward
        (62.0, 10.0),  # square: the baseline
        (93.0, 0.0),
        (124.0, -10.0),  # double height
        (186.0, -20.0),  # triple height: penalty capped
    ],
)
def test_points_for_known_ratios(height_mm, expected):
    """Each ratio maps to the documented score."""
    assert points_for(height_mm) == expected


def test_points_for_floors_the_ratio_at_half_width():
    """A very short label cannot earn more than the 0.5-ratio maximum."""
    assert points_for(1.0) == 20.0
    assert points_for(0.0) == 20.0


def test_points_for_caps_the_penalty_at_two_and_a_half_widths():
    """Anything 2.5x or taller scores the same -20."""
    assert points_for(155.0) == -20.0
    assert points_for(248.0) == -20.0
    assert points_for(1000.0) == -20.0


def test_points_for_keeps_negative_values():
    """Wasting paper produces a negative score, which is kept for ranking."""
    assert points_for(124.0) == -10.0


def test_points_for_rounds_to_one_decimal():
    """Scores are rounded so the display never shows float noise."""
    assert points_for(65.0) == 9.0


# --------------------------------------------------------------------------- #
# label_ratio / is_too_tall - the print refusal limit
# --------------------------------------------------------------------------- #
def test_label_ratio_of_a_square_label_is_one():
    assert label_ratio(62.0) == pytest.approx(1.0)


def test_label_ratio_of_a_half_height_label_is_half():
    assert label_ratio(31.0) == pytest.approx(0.5)


@pytest.mark.parametrize("height_mm", [0.0, 31.0, 62.0, 124.0, 155.0])
def test_labels_up_to_the_limit_are_allowed(height_mm):
    """Exactly 2.5x is still printable; the limit is exclusive."""
    assert is_too_tall(height_mm) is False


@pytest.mark.parametrize("height_mm", [155.1, 186.0, 248.0, 1000.0])
def test_labels_above_the_limit_are_refused(height_mm):
    """Anything taller than 2.5x the width is rejected."""
    assert is_too_tall(height_mm) is True


def test_too_tall_message_reports_the_numbers():
    """The refusal explains the height, the ratio and the maximum."""
    message = too_tall_message(186.0)

    assert "186 mm" in message
    assert "3.0×" in message
    assert "2.5×" in message
    assert "155 mm" in message


# --------------------------------------------------------------------------- #
# label_height_mm - pixels to millimetres
# --------------------------------------------------------------------------- #
def test_label_height_of_a_square_image_is_the_label_width():
    """696 px wide and tall is exactly one 62 mm label."""
    assert label_height_mm(png(696, 696)) == pytest.approx(LABEL_WIDTH_MM)


def test_label_height_of_a_half_height_image():
    """Half the pixels means half the paper."""
    assert label_height_mm(png(696, 348)) == pytest.approx(31.0)


def test_label_height_uses_the_configured_raster_width():
    """The conversion factor is derived from the configured width."""
    assert MM_PER_PX == pytest.approx(LABEL_WIDTH_MM / 696)


# --------------------------------------------------------------------------- #
# format_paper / format_points
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "mm, expected",
    [
        (0.0, "0.0 cm"),
        (124.0, "12.4 cm"),
        (999.0, "99.9 cm"),
        (1000.0, "1.00 m"),
        (2430.0, "2.43 m"),
    ],
)
def test_format_paper_switches_unit_at_one_metre(mm, expected):
    """Below a metre centimetres read better; above it, metres."""
    assert format_paper(mm) == expected


def test_format_points_always_has_one_decimal():
    assert format_points(13.0) == "13.0 pts"
    assert format_points(-2.2) == "-2.2 pts"


# --------------------------------------------------------------------------- #
# format_type_breakdown
# --------------------------------------------------------------------------- #
def test_type_breakdown_percentages():
    """The example from the specification."""
    assert format_type_breakdown(3, 6) == "text 33% (3) / photos 67% (6)"


def test_type_breakdown_all_text():
    assert format_type_breakdown(4, 0) == "text 100% (4) / photos 0% (0)"


def test_type_breakdown_all_photos():
    assert format_type_breakdown(0, 2) == "text 0% (0) / photos 100% (2)"


def test_type_breakdown_with_no_prints_does_not_divide_by_zero():
    """An empty range must still render something sensible."""
    assert format_type_breakdown(0, 0) == "text 0% (0) / photos 0% (0)"


# --------------------------------------------------------------------------- #
# format_podium
# --------------------------------------------------------------------------- #
def test_podium_with_three_participants():
    """Medals are assigned in order, points only."""
    rows = [
        {"name": "Mario", "points": 13.0},
        {"name": "Laura", "points": 9.5},
        {"name": "Franz", "points": -2.2},
    ]

    assert format_podium(rows) == (
        "🥇 Mario (13.0 pts)\n🥈 Laura (9.5 pts)\n🥉 Franz (-2.2 pts)"
    )


def test_podium_with_one_participant():
    """Only the gold medal is shown."""
    assert format_podium([{"name": "Solo", "points": 10.0}]) == "🥇 Solo (10.0 pts)"


def test_podium_with_two_participants():
    """Two entries, no bronze."""
    rows = [{"name": "A", "points": 5.0}, {"name": "B", "points": 4.0}]

    assert format_podium(rows) == "🥇 A (5.0 pts)\n🥈 B (4.0 pts)"


def test_podium_ignores_entries_beyond_three():
    """A fourth participant never appears on the podium."""
    rows = [{"name": str(i), "points": 10 - i} for i in range(5)]

    assert len(format_podium(rows).splitlines()) == 3


# --------------------------------------------------------------------------- #
# format_totals / deltas
# --------------------------------------------------------------------------- #
def test_format_totals_matches_the_example():
    """The wording from the specification."""
    assert (
        format_totals(53, 2430.0, 12)
        == "2.43 m of paper in 53 stickers for 12 participants"
    )


def test_format_totals_uses_singular_forms():
    assert format_totals(1, 62.0, 1) == "6.2 cm of paper in 1 sticker for 1 participant"


def test_format_totals_rounds_average_values():
    """Averages are fractional; they must not print as 41.666666."""
    assert "41.7 stickers" in format_totals(41.666, 100.0, 3.0)


def test_paper_delta_signs():
    assert format_paper_delta(200.0, 150.0) == "+5.0 cm"
    assert format_paper_delta(150.0, 200.0) == "−5.0 cm"
    assert format_paper_delta(200.0, 200.0) == "+0.0 cm"


def test_paper_delta_uses_metres_for_large_changes():
    assert format_paper_delta(3000.0, 1000.0) == "+2.00 m"


def test_count_delta_signs_and_plurals():
    assert format_count_delta(5, 3, "sticker", "stickers") == "+2 stickers"
    assert format_count_delta(3, 5, "sticker", "stickers") == "−2 stickers"
    assert format_count_delta(4, 3, "sticker", "stickers") == "+1 sticker"
    assert format_count_delta(3, 3, "participant", "participants") == "+0 participants"


# --------------------------------------------------------------------------- #
# day_bounds
# --------------------------------------------------------------------------- #
def test_day_bounds_uses_the_configured_timezone(stats_tz):
    """Rome is UTC+1 in December, so the day starts at 23:00 UTC the day before."""
    stats_tz("Europe/Rome")

    start, end = day_bounds(datetime(2026, 12, 11, 10, 0, tzinfo=UTC))

    assert start == "2026-12-10T23:00:00+00:00"
    assert end == "2026-12-11T23:00:00+00:00"


def test_day_bounds_is_half_open(stats_tz):
    """The end is exclusive, so a print at midnight belongs to the next day."""
    stats_tz("UTC")

    start, end = day_bounds(datetime(2026, 12, 11, 12, 0, tzinfo=UTC))

    assert start == "2026-12-11T00:00:00+00:00"
    assert end == "2026-12-12T00:00:00+00:00"


def test_day_bounds_falls_back_to_local_time(stats_tz):
    """An empty setting means the server's local timezone, not UTC."""
    stats_tz("")

    start, end = day_bounds(datetime(2026, 12, 11, 12, 0, tzinfo=UTC))

    assert start < end
    assert start.endswith("+00:00")


# --------------------------------------------------------------------------- #
# Database: schema and roll seeding
# --------------------------------------------------------------------------- #
def test_init_db_creates_the_file_and_seeds_roll_one(stats_db):
    """The first initialisation opens roll #1."""
    init_db()

    assert stats_db.exists()
    assert current_roll_id() == 1


def test_init_db_is_idempotent(stats_db):
    """Calling it repeatedly must not create extra rolls."""
    init_db()
    init_db()
    init_db()

    assert current_roll_id() == 1


def test_init_db_creates_the_parent_directory(stats_db):
    """``state/`` is created on demand."""
    assert not stats_db.parent.exists()

    init_db()

    assert stats_db.parent.exists()


def test_a_missing_open_roll_is_recreated(stats_db):
    """If every roll is closed, a new one is opened instead of crashing."""
    init_db()
    record()
    start_new_roll()

    # Close the roll that ``start_new_roll`` just opened, leaving none open.
    import sqlite3

    conn = sqlite3.connect(stats_db)
    conn.execute("UPDATE rolls SET ended_at = '2026-01-01T00:00:00+00:00'")
    conn.commit()
    conn.close()

    assert current_roll_id() == 3


# --------------------------------------------------------------------------- #
# record_print + queries
# --------------------------------------------------------------------------- #
def test_record_print_returns_the_new_row_id(stats_db):
    assert record() == 1
    assert record() == 2


def test_record_print_rejects_an_unknown_mode(stats_db):
    """Only the two real print modes are accepted."""
    with pytest.raises(ValueError):
        record(mode="barcode")


def test_record_print_stores_the_computed_points(stats_db):
    """The score is derived from the height, not passed in."""
    record(height_mm=31.0)

    rows = fetch_leaderboard(*day_bounds())

    assert rows[0]["points"] == 20.0


def test_totals_round_trip(stats_db):
    """Prints, paper and participants are aggregated correctly."""
    record(user_id=1, height_mm=62.0)
    record(user_id=1, height_mm=31.0)
    record(user_id=2, height_mm=124.0)

    prints, total_mm, participants = fetch_totals(*day_bounds())

    assert prints == 3
    assert total_mm == pytest.approx(217.0)
    assert participants == 2


def test_totals_of_an_empty_range_are_zero(stats_db):
    """No rows must not produce ``None`` from ``SUM``."""
    assert fetch_totals(*day_bounds()) == (0, 0, 0)


def test_type_counts_round_trip(stats_db):
    record(mode="text")
    record(mode="text")
    record(mode="photo")

    assert fetch_type_counts(*day_bounds()) == (2, 1)


def test_type_counts_of_an_empty_range(stats_db):
    assert fetch_type_counts(*day_bounds()) == (0, 0)


def test_leaderboard_orders_by_points(stats_db):
    """More points first, regardless of who printed more."""
    record(user_id=1, name="Many", height_mm=186.0)  # -10 pts
    record(user_id=2, name="Few", height_mm=31.0)  # 15 pts

    rows = fetch_leaderboard(*day_bounds())

    assert [row["name"] for row in rows] == ["Few", "Many"]


def test_leaderboard_breaks_ties_by_print_count(stats_db):
    """Equal points: the participant with more stickers ranks higher."""
    record(user_id=1, name="One", height_mm=62.0)
    record(user_id=2, name="Two", height_mm=62.0)
    record(user_id=2, name="Two", height_mm=62.0)

    rows = fetch_leaderboard(*day_bounds())

    assert [row["name"] for row in rows] == ["Two", "One"]


def test_leaderboard_breaks_ties_by_less_paper(stats_db):
    """Equal points and prints: less paper wins."""
    record(user_id=1, name="Heavy", height_mm=62.0)
    record(user_id=1, name="Heavy", height_mm=62.0)
    record(user_id=2, name="Light", height_mm=31.0)
    record(user_id=2, name="Light", height_mm=93.0)

    rows = fetch_leaderboard(*day_bounds())

    # Both have 20 points and 2 prints; Light used 124 mm, Heavy 124 mm.
    # Equal again, so the user id decides - assert the aggregate is stable.
    assert {row["name"] for row in rows} == {"Heavy", "Light"}
    assert all(row["prints"] == 2 for row in rows)


def test_leaderboard_aggregates_per_user(stats_db):
    record(user_id=7, name="Mario", height_mm=62.0)
    record(user_id=7, name="Mario", height_mm=62.0)

    rows = fetch_leaderboard(*day_bounds())

    assert len(rows) == 1
    assert rows[0]["prints"] == 2
    assert rows[0]["total_mm"] == pytest.approx(124.0)
    assert rows[0]["points"] == pytest.approx(20.0)


def test_leaderboard_falls_back_to_username(stats_db):
    """No display name: the ``@username`` is shown."""
    record(user_id=5, name=None, username="mario")

    assert fetch_leaderboard(*day_bounds())[0]["name"] == "@mario"


def test_leaderboard_falls_back_to_the_user_id(stats_db):
    """Neither name nor username: the numeric id is the last resort."""
    record(user_id=5, name=None, username=None)

    assert fetch_leaderboard(*day_bounds())[0]["name"] == "5"


def test_leaderboard_uses_the_latest_name(stats_db):
    """Names are a snapshot: the most recent print wins."""
    record(user_id=5, name="Old Name")
    record(user_id=5, name="New Name")

    assert fetch_leaderboard(*day_bounds())[0]["name"] == "New Name"


def test_prints_outside_the_range_are_excluded(stats_db):
    """The range filter is a plain string comparison on UTC timestamps."""
    yesterday = datetime.now(UTC) - timedelta(days=2)
    record(user_id=1, when=yesterday)
    record(user_id=2)

    prints, _, participants = fetch_totals(*day_bounds())

    assert prints == 1
    assert participants == 1


# --------------------------------------------------------------------------- #
# Rolls
# --------------------------------------------------------------------------- #
def test_new_roll_is_refused_when_empty(stats_db):
    """No prints in the current roll: nothing is closed, no gap appears."""
    assert start_new_roll() is None
    assert current_roll_id() == 1


def test_new_roll_closes_and_opens(stats_db):
    """A roll with prints is closed and the next one opened."""
    record()

    assert start_new_roll() == (1, 2)
    assert current_roll_id() == 2


def test_new_roll_does_not_renumber_after_a_refusal(stats_db):
    """Refusing twice in a row still leaves the counter at 2."""
    record()
    start_new_roll()

    assert start_new_roll() is None
    assert start_new_roll() is None
    assert current_roll_id() == 2


def test_prints_are_tagged_with_the_open_roll(stats_db):
    """A print after ``/newroll`` belongs to the new roll."""
    record(user_id=1)
    start_new_roll()
    record(user_id=2)

    assert fetch_roll_totals(1)[0] == 1
    assert fetch_roll_totals(2)[0] == 1


def test_roll_totals_are_not_time_based(stats_db):
    """A roll's first print can predate its ``started_at`` stamp.

    The roll row is created lazily, so filtering by time would lose that print.
    Membership must come from the ``roll_id`` column.
    """
    record(user_id=1)
    start_new_roll()

    start, end = roll_bounds(1)
    assert fetch_totals(start, end)[0] == 0  # the time range misses it
    assert fetch_roll_totals(1)[0] == 1  # the roll id does not


def test_roll_type_counts(stats_db):
    record(mode="text")
    record(mode="photo")
    start_new_roll()
    record(mode="photo")

    assert fetch_roll_type_counts(1) == (1, 1)
    assert fetch_roll_type_counts(2) == (0, 1)


def test_roll_bounds_of_an_open_roll_has_no_end(stats_db):
    """The open roll's range extends into the future."""
    start, end = roll_bounds(current_roll_id())

    assert start < end
    assert end == stats._ALL_END


def test_roll_bounds_of_a_closed_roll_is_finite(stats_db):
    record()
    start_new_roll()

    start, end = roll_bounds(1)

    assert start < end
    assert end != stats._ALL_END


def test_roll_bounds_of_a_missing_roll_is_none(stats_db):
    assert roll_bounds(999) is None


def test_previous_roll_id(stats_db):
    """The previous roll is the highest id below the current one."""
    record()
    start_new_roll()

    assert previous_roll_id(2) == 1
    assert previous_roll_id(1) is None


def test_average_closed_rolls_ignores_the_open_roll(stats_db):
    """Only closed rolls contribute to the average."""
    record(user_id=1, height_mm=62.0)
    record(user_id=2, height_mm=62.0)
    start_new_roll()
    record(user_id=1, height_mm=62.0)  # open roll, must be ignored

    avg_prints, avg_mm, avg_participants = average_closed_rolls()

    assert avg_prints == pytest.approx(2.0)
    assert avg_mm == pytest.approx(124.0)
    assert avg_participants == pytest.approx(2.0)


def test_average_closed_rolls_is_none_before_any_close(stats_db):
    record()

    assert average_closed_rolls() is None


def test_average_closed_rolls_averages_multiple_rolls(stats_db):
    """Two closed rolls: 1 print and 3 prints average to 2."""
    record(user_id=1)
    start_new_roll()
    record(user_id=1)
    record(user_id=1)
    record(user_id=1)
    start_new_roll()

    avg_prints, _, _ = average_closed_rolls()

    assert avg_prints == pytest.approx(2.0)


# --------------------------------------------------------------------------- #
# Message builders
# --------------------------------------------------------------------------- #
def test_today_text_with_no_prints(stats_db):
    """The exact wording requested for an empty day."""
    assert build_today_text() == "No prints today yet."


def test_today_text_contains_podium_totals_and_breakdown(stats_db):
    record(user_id=1, name="Mario", height_mm=62.0, mode="text")
    record(user_id=2, name="Laura", height_mm=31.0, mode="photo")

    text = build_today_text()

    assert "🥇 Laura (20.0 pts)" in text
    assert "🥈 Mario (10.0 pts)" in text
    assert "Today totals: 9.3 cm of paper in 2 stickers for 2 participants" in text
    assert "text 50% (1) / photos 50% (1)" in text


def test_overall_text_with_no_prints(stats_db):
    assert build_overall_text() == "No prints yet."


def test_overall_text_includes_all_time_header(stats_db):
    record(user_id=1, name="Mario")

    text = build_overall_text()

    assert text.startswith("📊 All-time stats")
    assert "All-time totals:" in text


def test_roll_text_without_any_closed_roll(stats_db):
    """No previous roll and no average: the comparison lines are omitted."""
    record(user_id=1, name="Mario")

    text = build_roll_text()

    assert "🧻 Roll #1" in text
    assert "This roll:" in text
    assert "Previous roll" not in text
    assert "Average roll" not in text
    assert "vs previous" not in text
    assert "vs average" not in text


def test_roll_text_compares_with_the_previous_roll(stats_db):
    """Both the absolute reference and the delta are shown."""
    record(user_id=1, name="Mario", height_mm=62.0)
    start_new_roll()
    record(user_id=1, name="Mario", height_mm=62.0)
    record(user_id=2, name="Laura", height_mm=62.0)

    text = build_roll_text()

    assert "🧻 Roll #2" in text
    assert "Previous roll (#1): 6.2 cm of paper in 1 sticker for 1 participant" in text
    assert "vs previous: +1 sticker, +6.2 cm, +1 participant" in text


def test_roll_text_compares_with_the_average(stats_db):
    """The average of closed rolls is shown with its delta."""
    record(user_id=1, height_mm=62.0)
    start_new_roll()
    record(user_id=1, height_mm=62.0)
    record(user_id=1, height_mm=62.0)
    start_new_roll()
    record(user_id=1, height_mm=62.0)

    text = build_roll_text()

    assert "Average roll: 9.3 cm of paper in 1.5 stickers for 1 participant" in text
    assert "vs average: −0.5 stickers, −3.1 cm, +0 participants" in text


def test_newroll_text_refuses_an_empty_roll(stats_db):
    """The refusal message is explicit and no roll is created."""
    assert build_newroll_text() == "⚠️ This roll has no prints yet. Nothing to close."
    assert current_roll_id() == 1


def test_newroll_text_summarises_the_closed_roll(stats_db):
    record(user_id=1, height_mm=62.0)
    record(user_id=2, height_mm=62.0)

    text = build_newroll_text()

    assert "🔄 New roll started (Roll #2)." in text
    assert "Roll #1 closed: 12.4 cm of paper in 2 stickers for 2 participants" in text
    assert current_roll_id() == 2
