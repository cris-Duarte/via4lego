import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageCms, ImageDraw

from app.catalog import BrickHit, Color, lab_for_rgb, rank
from app.config import Settings
from app.schemas import Part
from app.vision import Vision, decode_photo, jpeg, marker_png

from .fixtures import BLACK, MINT, WHITE, calibrated_photo, simple_photo


def test_display_p3_is_converted_and_embeds_srgb():
    path = Path("/System/Library/ColorSync/Profiles/Display P3.icc")
    if not path.is_file():
        pytest.skip("El perfil Display P3 del sistema requiere macOS")
    source = Image.new("RGB", (8, 8), (160, 78, 37))
    raw = io.BytesIO()
    source.save(raw, "PNG", icc_profile=path.read_bytes())
    normalized = decode_photo(raw.getvalue())
    assert normalized.getpixel((0, 0)) != source.getpixel((0, 0))
    with Image.open(io.BytesIO(jpeg(normalized))) as final:
        profile = ImageCms.getOpenProfile(io.BytesIO(final.info["icc_profile"]))
        assert "srgb" in ImageCms.getProfileDescription(profile).lower()


def test_photo_resizes_and_applies_exif_orientation():
    source = Image.new("RGB", (2400, 1200))
    rotation = Image.Exif()
    rotation[274] = 6
    raw = io.BytesIO()
    source.save(raw, "JPEG", exif=rotation)
    assert decode_photo(raw.getvalue()).size == (1024, 2048)


@pytest.mark.parametrize("perspective", [False, True])
def test_aruco_distinguishes_five_and_six_studs(tmp_path, perspective):
    vision = Vision(Settings(storage_dir=tmp_path))
    image = calibrated_photo(perspective=perspective)
    normalized = vision.analyze(image)
    assert normalized.calibrated
    assert len(normalized.detections) == 2
    assert [row.length_mm for row in normalized.detections] == pytest.approx([40, 48], abs=1.0)
    live = vision.analyze(image, live=True)
    assert live.calibrated and live.image.size == image.size
    for region in live.detections:
        assert region.box.x >= 0 and region.box.y >= 0


def test_uncalibrated_photo_does_not_claim_length(tmp_path):
    result = Vision(Settings(storage_dir=tmp_path)).analyze(simple_photo())
    assert len(result.detections) == 2
    assert not result.calibrated
    assert all(region.length_mm is None for region in result.detections)


def test_uncalibrated_photo_ignores_markers_and_background(tmp_path):
    photo = Image.new("RGB", (640, 400), (67, 44, 29))
    draw = ImageDraw.Draw(photo)
    draw.rectangle((0, 60, 639, 345), fill=MINT)
    draw.rectangle((235, 170, 340, 198), fill=BLACK)
    for marker_id, (x, y) in enumerate(((470, 90), (70, 100), (72, 260), (470, 246))):
        draw.rectangle((x - 7, y - 7, x + 55, y + 65), fill=WHITE)
        marker = Image.open(io.BytesIO(marker_png(marker_id))).resize((48, 48))
        photo.paste(marker.rotate(180) if marker_id == 0 else marker, (x, y))
    vision = Vision(Settings(storage_dir=tmp_path))
    for live in (False, True):
        result = vision.analyze(photo, live=live)
        assert not result.calibrated
        assert len(result.detections) == 1
        assert result.detections[0].box.x == pytest.approx(235 / 640, abs=0.01)


def test_ranking_distinguishes_axles_with_similar_provider_scores():
    expected = [
        Part(number=number, name=name, color_id=0, color_name="Black", rgb="05131D")
        for number, name in (("3706", "Technic Axle 6L"), ("32073", "Technic Axle 5L"))
    ]
    hits = [BrickHit(id=row.number, name=row.name, score=0.94) for row in expected]
    palette = [Color(id=0, name="Black", rgb="05131D")]
    lab = tuple(float(value) for value in np.asarray(lab_for_rgb("05131D")))
    assert rank(hits, expected, palette, lab, 40)[0].part.number == "32073"
    assert rank(hits, expected, palette, lab, 48)[0].part.number == "3706"
