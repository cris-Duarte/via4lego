from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.config import Settings
from app.main import create_app
from app.vision import Vision, jpeg

from .fixtures import BLACK, MINT, calibrated_photo

RED = (201, 26, 9)


def open_counter(storage: Path) -> TestClient:
    def unexpected_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected external request to {request.url.host}")

    settings = Settings(storage_dir=storage, database_url=None, yolo_weights=None)
    return TestClient(
        create_app(settings, httpx.MockTransport(unexpected_request)),
        base_url="http://127.0.0.1",
    )


def draw_photo(*, matching=True, different=True, touching=False):
    image = Image.new("RGB", (640, 400), MINT)
    draw = ImageDraw.Draw(image)
    if matching:
        draw.rectangle((110, 70, 170, 95), fill=BLACK)
        draw.rectangle((250, 62, 275, 122), fill=BLACK)
    if different:
        draw.rectangle((380, 70, 440, 95), fill=RED)
        draw.rectangle((470, 130, 515, 180), fill=BLACK)
        draw.rectangle((380, 230, 440, 275), fill=RED)
    if touching:
        draw.rectangle((100, 240, 221, 265), fill=BLACK)
    return image


def send_photo(socket, photo):
    socket.send_bytes(jpeg(photo))
    return socket.receive_json()


def select(socket, preview, index):
    socket.send_json({"type": "select_reference", "frame_id": preview["frame_id"], "index": index})
    return socket.receive_json()


def test_websocket_count_follows_visible_matching_pieces(tmp_path):
    with open_counter(tmp_path) as client:
        with client.websocket_connect("ws://127.0.0.1/ws/live-count") as socket:
            photo = draw_photo(touching=True)
            first = send_photo(socket, photo)
            second = send_photo(socket, photo)
            assert not first["reference_active"] and first["count"] is None
            assert second["frame_id"] > first["frame_id"]
            reference_index = next(
                i
                for i, region in enumerate(first["detections"])
                if region["box"]["x"] < 0.2 and region["box"]["y"] < 0.3
            )
            assert select(socket, first, reference_index) == {"type": "reference", "error": None}
            assert send_photo(socket, photo)["count"] is None
            result = send_photo(socket, photo)
            assert result["reference_active"]
            assert result["count"] == 2
            assert sorted(row["status"] for row in result["detections"]) == [
                "both",
                "color",
                "match",
                "match",
                "piece",
                "uncertain",
            ]
            empty = draw_photo(matching=False, different=False)
            assert send_photo(socket, empty)["count"] == 2
            assert send_photo(socket, empty)["count"] == 0
            assert send_photo(socket, photo)["count"] == 0
            assert send_photo(socket, photo)["count"] == 2
            invalid = Image.new("RGB", (640, 400), "white")
            assert send_photo(socket, invalid)["count"] is None
            assert send_photo(socket, photo)["count"] is None
            result = send_photo(socket, photo)
            color_index = next(
                i for i, row in enumerate(result["detections"]) if row["status"] == "color"
            )
            assert select(socket, result, color_index)["error"] is None
            send_photo(socket, photo)
            assert send_photo(socket, photo)["count"] == 1
        with client.websocket_connect("ws://127.0.0.1/ws/live-count") as socket:
            result = send_photo(socket, photo)
            assert result["count"] is None and not result["reference_active"]


def test_live_count_distinguishes_calibrated_axle_lengths(tmp_path):
    with (
        open_counter(tmp_path) as client,
        client.websocket_connect("ws://127.0.0.1/ws/live-count") as socket,
    ):
        photo = calibrated_photo(perspective=True)
        first = send_photo(socket, photo)
        assert first["calibrated"] and len(first["detections"]) == 2
        assert select(socket, first, 1)["error"] is None
        send_photo(socket, photo)
        result = send_photo(socket, photo)
        assert result["count"] == 1
        assert [row["status"] for row in result["detections"]] == ["piece", "match"]
        uncalibrated = send_photo(socket, draw_photo())
        assert uncalibrated["count"] is None and uncalibrated["warning"]
        assert select(socket, uncalibrated, 0)["error"] is None


def test_live_count_matches_asymmetric_piece_rotated_on_mat(tmp_path):
    photo = Image.new("RGB", (640, 400), MINT)
    sample = Image.new("RGB", (75, 65), MINT)
    draw = ImageDraw.Draw(sample)
    draw.rectangle((4, 4, 25, 60), fill=BLACK)
    draw.rectangle((4, 40, 69, 60), fill=BLACK)
    photo.paste(sample, (80, 100))
    photo.paste(sample.rotate(32, expand=True, fillcolor=MINT), (270, 80))
    with (
        open_counter(tmp_path) as client,
        client.websocket_connect("ws://127.0.0.1/ws/live-count") as socket,
    ):
        assert select(socket, send_photo(socket, photo), 0)["error"] is None
        send_photo(socket, photo)
        assert send_photo(socket, photo)["count"] == 2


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
    with (
        open_counter(tmp_path) as client,
        client.websocket_connect("ws://127.0.0.1/ws/live-count") as socket,
    ):
        first = send_photo(socket, photo)
        assert select(socket, first, 0)["error"] is None
        send_photo(socket, photo)
        result = send_photo(socket, photo)
        assert result["count"] == 1
        assert result["detections"][1]["status"] == "piece"
