from io import BytesIO
from wand.image import Image as WandImage
from wand.color import Color

def prepare_label(image_bytes: bytes, target_width: int = 696) -> BytesIO:
    with WandImage(blob=image_bytes) as img:
        # 1. Flatten alpha onto white background
        img.background_color = Color("white")
        img.alpha_channel = "remove"

        # 2. Resize proportionally to 696px width BEFORE dithering
        new_height = int(img.height * (target_width / img.width))
        img.resize(width=target_width, height=new_height)

        # 3. Grayscale + contrast stretch + clean o4x4 ordered halftone
        img.transform_colorspace("gray")
        img.level(black=0.15, white=0.85)
        img.ordered_dither("o4x4")
        img.type = "bilevel"

        # Export processed PNG into an in-memory buffer
        out = BytesIO()
        img.format = "png"
        img.save(file=out)
        out.seek(0)
        return out
