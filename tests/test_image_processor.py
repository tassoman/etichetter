"""Tests for ``app/image_processor.py``.

Two kinds of tests live here:

* ``_otsu_threshold`` and ``_photo_gamma`` are pure maths - easy to test with
  hand-made numbers.
* ``prepare_label_bytes`` needs the native ImageMagick library (through Wand).
  Those tests skip themselves if ImageMagick is missing.
"""

from io import BytesIO

import pytest

import app.image_processor as image_processor
from app.image_processor import _otsu_threshold, _photo_gamma, prepare_label_bytes


# --------------------------------------------------------------------------- #
# _otsu_threshold - picks the brightness that best separates "ink" from "paper"
# --------------------------------------------------------------------------- #
def test_otsu_empty_list_returns_midpoint():
    """No pixels at all -> fall back to a neutral 0.5."""
    assert _otsu_threshold([]) == 0.5


def test_otsu_single_distinct_value_returns_midpoint():
    """A uniform image (all one shade) has no meaningful split -> 0.5."""
    assert _otsu_threshold([127] * 100) == 0.5


def test_otsu_all_black_returns_midpoint():
    """An entirely black image is uniform, so no threshold can be found."""
    assert _otsu_threshold([0] * 500) == 0.5


def test_otsu_all_white_returns_midpoint():
    """An entirely white image is uniform as well."""
    assert _otsu_threshold([255] * 500) == 0.5


def test_otsu_finds_gap_between_two_clusters():
    """Two clearly separated shades -> the threshold lands between them."""
    # 50 dark pixels around 40-49, 50 light pixels around 200-209.
    dark = list(range(40, 50)) * 5
    light = list(range(200, 210)) * 5

    threshold = _otsu_threshold(dark + light)

    # The returned value is normalised to 0.0-1.0, so compare against the
    # two clusters divided by 255.
    assert 40 / 255 < threshold < 200 / 255


def test_otsu_dark_heavy_image_gets_low_threshold():
    """Mostly-dark image with a few light pixels -> a low (dark) threshold."""
    values = [20] * 900 + [240] * 100

    threshold = _otsu_threshold(values)

    assert threshold <= 20 / 255


def test_otsu_returns_value_between_zero_and_one():
    """Whatever the input, the result must be a usable normalised threshold."""
    threshold = _otsu_threshold([0] * 10 + [128] * 10 + [255] * 10)

    assert 0.0 <= threshold <= 1.0


# --------------------------------------------------------------------------- #
# _photo_gamma - brightens dark photos without blowing out bright ones
# --------------------------------------------------------------------------- #
def test_photo_gamma_pure_white_is_neutral():
    """An over-bright image must not be brightened further (clamped to 1.0)."""
    assert _photo_gamma([255] * 10) == 1.0


def test_photo_gamma_pure_black_is_maximum():
    """A fully dark image gets the strongest allowed boost."""
    assert _photo_gamma([0] * 10) == 1.4


def test_photo_gamma_at_target_brightness_is_neutral():
    """158/255 is almost exactly the 0.62 target brightness -> gamma near 1."""
    assert _photo_gamma([158] * 10) == pytest.approx(1.0, abs=0.01)


def test_photo_gamma_mid_dark_image_is_boosted_but_bounded():
    """A mid-dark image is brightened, staying inside the 1.0-1.4 range."""
    gamma = _photo_gamma([100] * 10)

    assert 1.0 < gamma <= 1.4


def test_photo_gamma_always_within_bounds():
    """No sample may ever produce a gamma outside [1.0, 1.4]."""
    for value in (0, 50, 100, 150, 200, 255):
        gamma = _photo_gamma([value] * 5)
        assert 1.0 <= gamma <= 1.4


# --------------------------------------------------------------------------- #
# prepare_label_bytes - the full pipeline (needs ImageMagick)
# --------------------------------------------------------------------------- #
def test_prepare_label_bytes_rejects_unknown_mode(sample_png):
    """Only 'text' and 'photo' exist; anything else is a programmer error."""
    with pytest.raises(ValueError, match="mode must be"):
        prepare_label_bytes(sample_png, "bogus")


def test_prepare_label_bytes_text_mode_returns_png(
    sample_png, magick_available
):
    """Text mode produces a valid PNG that is exactly the target label width."""
    if not magick_available:
        pytest.skip("ImageMagick (Wand) is not available")

    from PIL import Image

    result = prepare_label_bytes(sample_png, "text")

    assert result.startswith(b"\x89PNG")
    with Image.open(BytesIO(result)) as produced:
        assert produced.width == image_processor.TARGET_WIDTH


def test_prepare_label_bytes_photo_mode_returns_png(sample_png, magick_available):
    """Photo mode also produces a valid PNG at the target label width."""
    if not magick_available:
        pytest.skip("ImageMagick (Wand) is not available")

    from PIL import Image

    result = prepare_label_bytes(sample_png, "photo")

    assert result.startswith(b"\x89PNG")
    with Image.open(BytesIO(result)) as produced:
        assert produced.width == image_processor.TARGET_WIDTH


def test_prepare_label_bytes_text_mode_is_bilevel(sample_png, magick_available):
    """Text mode must end up black-and-white only, never greyscale."""
    if not magick_available:
        pytest.skip("ImageMagick (Wand) is not available")

    from PIL import Image

    result = prepare_label_bytes(sample_png, "text")

    with Image.open(BytesIO(result)) as produced:
        # A bilevel image is reported as mode "1" by Pillow.
        assert produced.mode == "1"