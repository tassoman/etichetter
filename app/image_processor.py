from io import BytesIO
from wand.image import Image as WandImage
from wand.color import Color
from app.config import TARGET_WIDTH


def prepare_label_bytes(image_bytes: bytes, mode: str) -> bytes:
    with WandImage(blob=image_bytes) as img:
        img.background_color = Color("white")
        img.alpha_channel = "remove"

        new_height = int(img.height * (TARGET_WIDTH / img.width))
        img.resize(width=TARGET_WIDTH, height=new_height)

        img.transform_colorspace("gray")
        if mode == "text":
            img.threshold(0.70)
        else:
            img.level(black=0.15, white=0.85)
            img.ordered_dither("o4x4")

        img.type = "bilevel"

        buf = BytesIO()
        img.format = "png"
        img.save(file=buf)
        return buf.getvalue()
