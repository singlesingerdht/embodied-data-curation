import base64
from hashlib import sha256
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont


def picture(image):
    buf = BytesIO()
    image.save(buf, format="PNG", compress_level=3)
    data = buf.getvalue()
    return dict(
        type="image_url", image_url=dict(url="data:image/png;base64," + base64.b64encode(data).decode())
    ), sha256(data).hexdigest()


def footer(image, code):
    # No source pixels covered, cropped, scaled, or replaced.
    page = Image.new("RGB", (max(160, image.width), image.height + 52), "white")
    page.paste(image, (0, 0))
    ImageDraw.Draw(page).text(
        (page.width // 2, image.height + 26),
        code,
        font=ImageFont.load_default(size=38),
        fill="black",
        anchor="mm",
        stroke_width=1,
    )
    return page
