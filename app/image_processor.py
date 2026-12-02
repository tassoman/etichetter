from io import BytesIO

from wand.color import Color
from wand.image import Image as WandImage

from app.config import TARGET_WIDTH

_SAMPLE_MAX_DIMENSION = 128
_PHOTO_TARGET_BRIGHTNESS = 0.62
_PHOTO_BRIGHTNESS_RESPONSE = 2.25
_PHOTO_MAX_GAMMA = 1.4


def _sample_grayscale_pixels(img: WandImage) -> list[int]:
    scale = min(1.0, _SAMPLE_MAX_DIMENSION / max(img.width, img.height))
    sample_width = max(1, round(img.width * scale))
    sample_height = max(1, round(img.height * scale))

    with img.clone() as sample:
        sample.resize(
            width=sample_width,
            height=sample_height,
            filter="triangle",
        )
        return list(sample.export_pixels(channel_map="I", storage="char"))


def _otsu_threshold(values: list[int]) -> float:
    histogram = [0] * 256
    for value in values:
        histogram[value] += 1

    total = len(values)
    if not total or len({value for value in values}) == 1:
        return 0.5

    total_intensity = sum(value * count for value, count in enumerate(histogram))
    background_weight = 0
    background_intensity = 0
    maximum_variance = -1.0
    threshold = 127

    for value, count in enumerate(histogram):
        background_weight += count
        if background_weight == 0:
            continue

        foreground_weight = total - background_weight
        if foreground_weight == 0:
            break

        background_intensity += value * count
        background_mean = background_intensity / background_weight
        foreground_mean = (
            total_intensity - background_intensity
        ) / foreground_weight
        variance = (
            background_weight
            * foreground_weight
            * (background_mean - foreground_mean) ** 2
        )
        if variance > maximum_variance:
            maximum_variance = variance
            threshold = value

    return threshold / 255


def _photo_gamma(sample: list[int]) -> float:
    average_brightness = sum(sample) / (len(sample) * 255)
    gamma = 1 + (
        _PHOTO_TARGET_BRIGHTNESS - average_brightness
    ) * _PHOTO_BRIGHTNESS_RESPONSE
    return min(_PHOTO_MAX_GAMMA, max(1.0, gamma))


def prepare_label_bytes(image_bytes: bytes, mode: str) -> bytes:
    if mode not in ("text", "photo"):
        raise ValueError("mode must be 'text' or 'photo'")

    with WandImage(blob=image_bytes) as img:
        img.auto_orient()
        img.background_color = Color("white")
        img.alpha_channel = "remove"

        new_height = max(1, round(img.height * (TARGET_WIDTH / img.width)))
        img.resize(width=TARGET_WIDTH, height=new_height, filter="lanczos")
        img.transform_colorspace("gray")

        sample = _sample_grayscale_pixels(img)
        img.unsharp_mask(
            sigma=0.5,
            amount=0.35,
            threshold=0.01 * img.quantum_range,
        )

        if mode == "text":
            img.threshold(_otsu_threshold(sample))
            img.type = "bilevel"
        else:
            img.gamma(_photo_gamma(sample))

        buf = BytesIO()
        img.format = "png"
        img.save(file=buf)
        return buf.getvalue()
