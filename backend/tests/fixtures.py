import io

import cv2
import numpy as np
from PIL import Image, ImageDraw

from app.vision import MARKER_POSITIONS, MARKER_SIZE, marker_png

MINT = (131, 220, 177)
BLACK = (5, 19, 29)
WHITE = (250, 250, 250)
THUMB = "https://cdn.rebrickable.com/media/test/catalog.jpg"


def simple_photo() -> Image.Image:
    image = Image.new("RGB", (640, 400), MINT)
    draw = ImageDraw.Draw(image)
    draw.rectangle((120, 100, 280, 125), fill=BLACK)
    draw.rectangle((360, 195, 520, 245), fill=(201, 26, 9))
    return image


def calibrated_photo(*, perspective: bool = False) -> Image.Image:
    image = Image.new("RGB", (1320, 1020), MINT)
    draw = ImageDraw.Draw(image)
    for marker_id, (x, y) in enumerate(MARKER_POSITIONS):
        left, top = (x + 20) * 3, (y + 20) * 3
        side = MARKER_SIZE * 3
        draw.rectangle((left - 12, top - 12, left + side + 11, top + side + 11), fill=WHITE)
        marker = Image.open(io.BytesIO(marker_png(marker_id))).resize((side, side))
        image.paste(marker, (left, top))
    draw.rectangle((360, 405, 360 + 40 * 3, 420), fill=BLACK)
    draw.rectangle((700, 510, 700 + 48 * 3, 525), fill=BLACK)
    if not perspective:
        return image
    source = np.float32([(0, 0), (1319, 0), (1319, 1019), (0, 1019)])
    target = np.float32([(115, 40), (1300, 60), (1200, 990), (60, 870)])
    transform = cv2.getPerspectiveTransform(source, target)
    return Image.fromarray(
        cv2.warpPerspective(np.asarray(image), transform, image.size, borderValue=MINT)
    )


def raw_color(color_id: int = 0) -> dict[str, object]:
    if color_id == 0:
        return {
            "id": 0,
            "name": "Black",
            "rgb": "05131D",
            "external_ids": {"BrickLink": {"ext_ids": [11]}},
        }
    return {"id": 4, "name": "Red", "rgb": "C91A09"}


def raw_piece(
    number: str = "32073",
    name: str = "Technic Axle 5L",
    quantity: int = 1,
    *,
    color_id: int = 0,
    spare: bool = False,
    bricklink: list[str] | None = None,
) -> dict[str, object]:
    return {
        "is_spare": spare,
        "quantity": quantity,
        "color": raw_color(color_id),
        "part": {
            "part_num": number,
            "name": name,
            "part_cat_id": 1,
            "part_img_url": THUMB,
            "external_ids": {"BrickLink": [number] if bricklink is None else bricklink},
        },
    }
