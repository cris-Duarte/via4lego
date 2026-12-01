from base64 import b64decode
from io import BytesIO
from pathlib import Path

import httpx
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageEnhance

from app.config import Settings
from app.main import create_app
from app.vision import MARKER_POSITIONS, Vision, jpeg, marker_png

from .fixtures import BLACK, MINT, WHITE, calibrated_photo

RED = (201, 26, 9)
BROWN = (111, 66, 35)
MINT_COUNT = "/api/photo-count?surface=mint"
WOOD_COUNT = "/api/photo-count"
BACKGROUND = "/api/photo-count/background"


def open_counter(storage: Path) -> TestClient:
    def unexpected_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected external request to {request.url.host}")

    settings = Settings(storage_dir=storage, database_url=None, yolo_weights=None)
    return TestClient(
        create_app(settings, httpx.MockTransport(unexpected_request)), base_url="http://127.0.0.1"
    )


def wood_photo(texture: Image.Image | None = None) -> Image.Image:
    if texture is None:
        y, x = np.indices((680, 880))
        grain = 5 * np.sin(x / 2) + 7 * np.cos(x / 11 + y / 150) - 12 * ((y > 290) & (y < 330))
        rgb = np.clip(np.array([171, 136, 88]) + grain[:, :, None], 0, 255).astype(np.uint8)
        texture = Image.fromarray(rgb)
    image = texture.resize((880, 680))
    draw = ImageDraw.Draw(image)
    for index, (x, y) in enumerate(MARKER_POSITIONS):
        left, top = 40 + 2 * x, 40 + 2 * y
        draw.rectangle((left - 7, top - 7, left + 54, top + 54), fill=WHITE)
        marker = Image.open(BytesIO(marker_png(index))).resize((48, 48))
        image.paste(marker, (left, top))
    return image


def add_pieces(base, first, second):
    image = base.copy()
    draw = ImageDraw.Draw(image)
    for i, color in enumerate([first[0]] * first[1] + [second[0]] * second[1]):
        x, y = 130 + i % 6 * 105, 160 + i // 6 * 95
        draw.rectangle((x, y, x + 60, y + 24), fill=color)
    return image


def photo_file(photo):
    return "foto.jpg", jpeg(photo), "image/jpeg"


def count(client, photo, background=None):
    files = {"photo": photo_file(photo)}
    if background is not None:
        files["background"] = photo_file(background)
    response = client.post(MINT_COUNT if background is None else WOOD_COUNT, files=files)
    assert response.status_code == 200, response.text
    return response.json()


def thumbnail_center(result):
    raw = b64decode(result["thumbnail"].split(",", 1)[1])
    with Image.open(BytesIO(raw)) as image:
        return image.getpixel((image.width // 2, image.height // 2))


def test_wood_registration_and_majority_from_each_photo(tmp_path):
    with open_counter(tmp_path) as client:
        empty = wood_photo()
        missing = client.post(WOOD_COUNT, files={"photo": photo_file(empty)})
        assert missing.status_code == 422 and "Registrá la mesa" in missing.json()["detail"]
        registration = client.post(BACKGROUND, files={"photo": photo_file(empty)})
        assert registration.json() == {"calibrated": True}
        clear = count(client, empty, empty)
        assert clear["count"] == 0 and clear["thumbnail"] is None
        assert count(client, ImageEnhance.Brightness(empty).enhance(1.035), empty)["count"] == 0

        red_wins = add_pieces(empty, (RED, 10), (BROWN, 2))
        result = count(client, red_wins, empty)
        assert result["calibrated"]
        assert result["count"] == 10
        assert [row["status"] for row in result["detections"]].count("color") == 2
        assert [row["status"] for row in result["detections"]].count("match") == 10
        assert result["detections"][result["representative"]]["status"] == "match"
        red_jpeg = result["thumbnail"]
        assert thumbnail_center(result)[0] > 170

        tie = count(client, add_pieces(empty, (RED, 2), (BROWN, 2)), empty)
        assert tie["status"] == "tie" and tie["count"] is None and tie["thumbnail"] is None
        brown_wins = add_pieces(empty, (RED, 2), (BROWN, 3))
        switched = count(client, brown_wins, empty)
        assert switched["count"] == 3 and switched["thumbnail"] != red_jpeg
        assert thumbnail_center(switched)[0] < 155

        no_marker = brown_wins.copy()
        ImageDraw.Draw(no_marker).rectangle((32, 32, 95, 95), fill=(171, 136, 88))
        for endpoint, files in [
            (BACKGROUND, {"photo": photo_file(no_marker)}),
            (WOOD_COUNT, {"photo": photo_file(no_marker), "background": photo_file(empty)}),
        ]:
            rejected = client.post(endpoint, files=files)
            assert rejected.status_code == 422
            assert "cuatro marcadores ArUco" in rejected.json()["detail"]
        assert count(client, brown_wins, empty)["count"] == 3


def test_mint_reports_divergences_and_touching_without_manual_reference(tmp_path):
    photo = Image.new("RGB", (640, 400), MINT)
    draw = ImageDraw.Draw(photo)
    draw.rectangle((110, 70, 170, 95), fill=BLACK)
    draw.rectangle((250, 62, 275, 122), fill=BLACK)
    draw.rectangle((380, 70, 440, 95), fill=RED)
    draw.rectangle((470, 130, 515, 180), fill=BLACK)
    draw.rectangle((380, 230, 440, 275), fill=RED)
    draw.rectangle((100, 240, 221, 265), fill=BLACK)
    with open_counter(tmp_path) as client:
        result = count(client, photo)
        assert result["count"] == 2
        assert sorted(row["status"] for row in result["detections"]) == [
            "both",
            "color",
            "match",
            "match",
            "piece",
            "uncertain",
        ]
        assert count(client, Image.new("RGB", (640, 400), MINT))["count"] == 0


def test_mint_distinguishes_calibrated_axle_lengths(tmp_path):
    with open_counter(tmp_path) as client:
        photo = calibrated_photo(perspective=True)
        result = count(client, photo)
        assert result["calibrated"] and len(result["detections"]) == 2
        assert result["status"] == "tie" and result["count"] is None


def test_mint_matches_rotated_asymmetric_piece(tmp_path):
    photo = Image.new("RGB", (640, 400), MINT)
    sample = Image.new("RGB", (75, 65), MINT)
    draw = ImageDraw.Draw(sample)
    draw.rectangle((4, 4, 25, 60), fill=BLACK)
    draw.rectangle((4, 40, 69, 60), fill=BLACK)
    photo.paste(sample, (80, 100))
    photo.paste(sample.rotate(32, expand=True, fillcolor=MINT), (270, 80))
    with open_counter(tmp_path) as client:
        assert count(client, photo)["count"] == 2


def test_shape_descriptor_keeps_holes_in_the_foreground_mask(tmp_path):
    photo = Image.new("RGB", (640, 400), MINT)
    draw = ImageDraw.Draw(photo)
    draw.rectangle((80, 90, 180, 130), fill=BLACK)
    draw.rectangle((220, 90, 320, 130), fill=BLACK)
    draw.ellipse((240, 101, 256, 117), fill=MINT)
    draw.ellipse((280, 101, 296, 117), fill=MINT)
    vision = Vision(Settings(storage_dir=tmp_path, yolo_weights=None))
    detected = vision.analyze(photo, live=True, describe=True).detections
    assert len(detected) == 2
    assert detected[0].shape and detected[0].shape.holes == 0
    assert detected[1].shape and detected[1].shape.holes == 2
    with open_counter(tmp_path) as client:
        assert count(client, photo)["status"] == "tie"
