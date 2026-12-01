import hashlib
import io
import logging
import os
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageCms, ImageOps

from .config import Settings
from .schemas import Box

MAX_UPLOAD = 16 * 1024 * 1024
MAX_PIXELS = 25_000_000
MAT_WIDTH, MAT_HEIGHT = 400, 300
MARKER_SIZE = 24
MAT_INSET = 30
MARKER_POSITIONS = ((0, 0), (376, 0), (376, 276), (0, 276))
DICTIONARY = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
OPENING_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
log = logging.getLogger(__name__)

type Pixels = NDArray[np.uint8]
type Matrix = NDArray[np.float64]
type MarkerCorners = dict[int, NDArray[np.float32]]


class InvalidPhotoError(ValueError):
    pass


def decode_photo(data: bytes, max_side: int = 2048) -> Image.Image:
    if not data or len(data) > MAX_UPLOAD:
        raise InvalidPhotoError("Elegí una foto JPEG, PNG o WebP de hasta 16 MB")
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
            if source.width * source.height > MAX_PIXELS:
                raise InvalidPhotoError("La foto supera los 25 megapíxeles")
            image = ImageOps.exif_transpose(source, in_place=False)
            assert image is not None
            if (profile := image.info.get("icc_profile")) and isinstance(profile, bytes):
                image = ImageCms.profileToProfile(
                    image, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB"
                )
                assert image is not None
            else:
                image = image.convert("RGB")
            image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            return image
    except (Image.DecompressionBombError, ImageCms.PyCMSError, OSError, SyntaxError) as exc:
        raise InvalidPhotoError("No se pudo leer la foto o convertir su perfil de color") from exc


def jpeg(image: Image.Image, quality: int = 91) -> bytes:
    output = io.BytesIO()
    image.save(output, "JPEG", quality=quality, icc_profile=SRGB)
    return output.getvalue()


def crop(image: Image.Image, box: Box, max_side: int = 640) -> Image.Image:
    width, height = image.size
    left, top = int(box.x * width), int(box.y * height)
    right = min(width, max(left + 1, round((box.x + box.w) * width)))
    bottom = min(height, max(top + 1, round((box.y + box.h) * height)))
    piece = image.crop((left, top, right, bottom))
    piece.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return piece


def marker_png(marker_id: int) -> bytes:
    marker = cv2.aruco.generateImageMarker(DICTIONARY, marker_id, 240)
    output = io.BytesIO()
    Image.fromarray(marker).save(output, "PNG")
    return output.getvalue()


@dataclass(frozen=True)
class Calibration:
    transform: Matrix
    pixels_per_mm: float
    width: int
    height: int


def detect_markers(frame: Pixels) -> MarkerCorners:
    gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
    parameters = cv2.aruco.DetectorParameters()
    parameters.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    detector = cv2.aruco.ArucoDetector(DICTIONARY, parameters)
    corners, ids, _ = detector.detectMarkers(gray)
    if ids is None:
        return {}
    return {
        int(marker): np.asarray(corner, dtype=np.float32).reshape(4, 2)
        for marker, corner in zip(ids.flat, corners, strict=True)
        if int(marker) in range(4)
    }


def calibrate(by_id: MarkerCorners, *, resolution: float | None = None) -> Calibration | None:
    if not all(marker in by_id for marker in range(4)):
        return None
    source = np.concatenate([by_id[marker] for marker in range(4)]).astype(np.float32)
    target = np.array(
        [
            (x + dx - MAT_INSET, y + dy - MAT_INSET)
            for x, y in MARKER_POSITIONS
            for dx, dy in ((0, 0), (MARKER_SIZE, 0), (MARKER_SIZE, MARKER_SIZE), (0, MARKER_SIZE))
        ],
        dtype=np.float32,
    )
    transform, _ = cv2.findHomography(source, target)
    if transform is None or not np.isfinite(transform).all():
        return None
    mapped = cv2.perspectiveTransform(source[None, ...], transform)[0]
    if float(np.max(np.linalg.norm(mapped - target, axis=1))) > 2.0:
        return None
    scale = resolution or min(
        5.5, max(0.75, float(np.linalg.norm(source[0] - source[5])) / MAT_WIDTH)
    )
    scaled_transform = np.asarray(np.diag([scale, scale, 1.0]) @ transform, dtype=np.float64)
    return Calibration(
        scaled_transform,
        scale,
        round((MAT_WIDTH - 2 * MAT_INSET) * scale),
        round((MAT_HEIGHT - 2 * MAT_INSET) * scale),
    )


@dataclass(frozen=True)
class PieceShape:
    short_side: float
    long_side: float
    mask: Pixels
    holes: int
    area: float


@dataclass(frozen=True)
class Geometry:
    box: Box
    collision: bool
    length_mm: float | None
    lab: tuple[float, float, float] | None
    shape: PieceShape | None = None


@dataclass(frozen=True)
class Analyzed:
    image: Image.Image
    detections: list[Geometry]
    calibrated: bool
    engine: str
    warning: str | None


def bounded_box(left: float, top: float, right: float, bottom: float) -> Box | None:
    x, y = max(0.0, left), max(0.0, top)
    r, b = min(1.0, right), min(1.0, bottom)
    if r <= x or b <= y:
        return None
    return Box(x=x, y=y, w=r - x, h=b - y)


def mint_mask(frame: Pixels) -> NDArray[np.uint8]:
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    mint = cv2.inRange(
        hsv, np.array([37, 24, 80], dtype=np.uint8), np.array([97, 255, 255], dtype=np.uint8)
    )
    # Improve green-piece separation when the tapete occupies a clear majority.
    samples = hsv[::4, ::4][mint[::4, ::4] > 0]
    if len(samples) >= mint.size * 0.023:
        hue, saturation, light = np.median(samples, axis=0)
        lower = np.array([max(36, hue - 15), max(24, saturation - 74), max(75, light - 65)])
        upper = np.array([min(98, hue + 15), min(255, saturation + 78), min(255, light + 55)])
        mint = cv2.inRange(hsv, lower.astype(np.uint8), upper.astype(np.uint8))
    return np.asarray(mint, dtype=np.uint8)


def describe_shape(mask: Pixels, contour: NDArray[np.int32], unit: float) -> PieceShape | None:
    center, sides, angle = cv2.minAreaRect(contour)
    short, long = sorted(sides)
    area = cv2.countNonZero(mask)
    if short < 5 or area < 36:
        return None
    transform = cv2.getRotationMatrix2D(center, angle, 56 / long)
    transform[0, 2] += 32 - center[0]
    transform[1, 2] += 32 - center[1]
    canonical = np.asarray(
        cv2.warpAffine(mask, transform, (64, 64), flags=cv2.INTER_NEAREST),
        dtype=np.uint8,
    )
    borders, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    holes = (
        sum(
            parent >= 0 and cv2.contourArea(border) >= max(6, area * 0.008)
            for border, (_, _, _, parent) in zip(borders, hierarchy[0], strict=True)
        )
        if hierarchy is not None
        else 0
    )
    return PieceShape(short / unit, long / unit, canonical, holes, area / unit**2)


def component_geometry(
    frame: Pixels,
    mint: Pixels,
    scale: float | None,
    *,
    live: bool,
    mat: Pixels | None,
    marker_centers: list[tuple[float, float]],
    describe: bool = False,
) -> tuple[list[Geometry], str | None]:
    height, width = frame.shape[:2]
    if cv2.countNonZero(mint) < width * height * 0.12:
        return [], "No se reconoce el tapete menta. Podés dibujar los recortes a mano."
    foreground = np.asarray(cv2.bitwise_not(mint), dtype=np.uint8)
    if mat is not None:
        cv2.bitwise_and(foreground, mat, dst=foreground)
    return foreground_geometry(
        frame,
        foreground,
        scale,
        live=live,
        mask_limit=mat,
        marker_centers=marker_centers,
        describe=describe,
    )


def foreground_geometry(
    frame: Pixels,
    foreground: Pixels,
    scale: float | None,
    *,
    live: bool,
    describe: bool = False,
    mask_limit: Pixels | None = None,
    marker_centers: list[tuple[float, float]] | None = None,
) -> tuple[list[Geometry], str | None]:
    height, width = frame.shape[:2]
    foreground = np.asarray(
        cv2.morphologyEx(foreground, cv2.MORPH_OPEN, OPENING_KERNEL), dtype=np.uint8
    )
    contours, _ = cv2.findContours(foreground, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    min_area = (scale or max(1.0, width / MAT_WIDTH)) ** 2 * 7
    lab_frame = cv2.cvtColor(frame, cv2.COLOR_RGB2LAB) if describe or not live else None
    mat_border = (
        cv2.subtract(mask_limit, cv2.erode(mask_limit, OPENING_KERNEL))
        if describe and mask_limit is not None
        else None
    )
    result = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < min_area or area > width * height * 0.4:
            continue
        if marker_centers and any(
            cv2.pointPolygonTest(contour, center, False) >= 0 for center in marker_centers
        ):
            continue
        x, y, w, h = cv2.boundingRect(contour)
        boundary = x <= 1 or y <= 1 or x + w >= width - 1 or y + h >= height - 1
        local = np.zeros((h, w), dtype=np.uint8)
        shifted = np.asarray(contour, dtype=np.int32) - np.array([x, y], dtype=np.int32)
        cv2.drawContours(local, [shifted], -1, (255,), cv2.FILLED)
        cv2.bitwise_and(local, foreground[y : y + h, x : x + w], dst=local)
        distance = cv2.distanceTransform(local, cv2.DIST_L2, 3)
        core = np.asarray(distance > max(1.6, min(w, h) * 0.11), dtype=np.uint8)
        _, _, stats, _ = cv2.connectedComponentsWithStats(core)
        large_cores = sum(int(s[cv2.CC_STAT_AREA]) > max(min_area, area * 0.08) for s in stats[1:])
        hull = cv2.convexHull(contour)
        solidity = area / max(cv2.contourArea(hull), 1)
        collision = boundary or (large_cores > 1 and solidity < 0.86)
        if mat_border is not None and cv2.countNonZero(
            cv2.bitwise_and(local, mat_border[y : y + h, x : x + w])
        ):
            collision = True
        color = None
        if lab_frame is not None:
            values = lab_frame[y : y + h, x : x + w][local > 0]
            if len(values):
                light, a, b = np.median(values, axis=0)
                color = (float(light) * 100 / 255, float(a) - 128, float(b) - 128)
        pad = max(2, round(min(w, h) * 0.08))
        box = bounded_box(
            (x - pad) / width, (y - pad) / height, (x + w + pad) / width, (y + h + pad) / height
        )
        if box is not None:
            # The furthest points of a long thin object follow its real diagonal axis.
            length = max(cv2.minAreaRect(contour)[1]) / scale if scale and not live else None
            shape = describe_shape(local, shifted, scale or 1.0) if describe else None
            result.append(Geometry(box, collision, length, color, shape))
    result.sort(key=lambda geometry: (round(geometry.box.y, 2), geometry.box.x))
    if len(result) > 250:
        return result[:250], "El lote supera 250 regiones. Separá las piezas en lotes más chicos."
    return result, None


def mat_region(mint: Pixels) -> Pixels | None:
    contours, _ = cv2.findContours(mint, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    main = max(contours, key=cv2.contourArea, default=None)
    if main is None:
        return None
    area = cv2.contourArea(main)
    if area < max(mint.size * 0.12, cv2.countNonZero(mint) * 0.55):
        return None
    region = np.zeros_like(mint)
    cv2.drawContours(region, [main], -1, (255,), cv2.FILLED)
    return region


def overlap(a: Box, b: Box) -> tuple[float, float]:
    w = max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    h = max(0.0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    return w * h, min(a.w * a.h, b.w * b.h)


class Vision:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model = None
        self.load_attempted = False
        self.lock = threading.Lock()

    def _load(self) -> None:
        path = self.settings.yolo_weights
        if not path:
            return
        try:
            if path.suffix != ".pt" or not path.is_file():
                raise ValueError("Se requiere un archivo .pt local")
            with path.open("rb") as file:
                checksum = hashlib.file_digest(file, "sha256").hexdigest()
            if checksum != (self.settings.yolo_sha256 or "").lower():
                raise ValueError("SHA-256 incorrecto o ausente")
            os.environ.setdefault("YOLO_CONFIG_DIR", str(self.settings.storage_dir))
            os.environ.setdefault("YOLO_AUTOINSTALL", "false")
            os.environ.setdefault("YOLO_OFFLINE", "true")
            import torch
            from ultralytics import YOLO

            if not torch.backends.mps.is_available():
                raise RuntimeError("MPS no está disponible")
            self.model = YOLO(str(path), task="detect")
        except Exception as exc:
            log.warning("YOLO desactivado: %s", exc)

    def _model_boxes(self, rgb: Pixels) -> list[Box] | None:
        if self.settings.yolo_weights is None:
            return None
        with self.lock:
            if not self.load_attempted:
                self.load_attempted = True
                self._load()
            if self.model is None:
                return None
            try:
                results = self.model.predict(
                    cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                    device="mps",
                    imgsz=640,
                    conf=0.3,
                    max_det=250,
                    verbose=False,
                )
                if not results or results[0].boxes is None:
                    return []
                boxes = []
                for x, y, right, bottom in results[0].boxes.xyxyn.cpu().tolist():
                    if box := bounded_box(x, y, right, bottom):
                        boxes.append(box)
                return boxes
            except Exception as exc:
                log.warning("Error de YOLO/MPS. Se usará OpenCV: %s", exc)
                self.model = None
                return None

    def analyze(
        self, image: Image.Image, *, live: bool = False, describe: bool = False
    ) -> Analyzed:
        frame = np.asarray(image, dtype=np.uint8)
        markers = detect_markers(frame)
        calibration = calibrate(markers)
        rgb = frame
        if calibration:
            warped = cv2.warpPerspective(
                frame, calibration.transform, (calibration.width, calibration.height)
            )
            rgb = np.asarray(warped, dtype=np.uint8)
        scale = calibration.pixels_per_mm if calibration else None
        mint = mint_mask(rgb)
        mat = None if calibration else mat_region(mint)
        marker_centers = []
        if not calibration:
            for corners in markers.values():
                x, y = corners.mean(axis=0)
                marker_centers.append((float(x), float(y)))
        boxes = None if describe else self._model_boxes(rgb)
        if boxes and not calibration:
            height, width = rgb.shape[:2]
            boxes = [
                box
                for box in boxes
                if (
                    mat is None
                    or mat[int((box.y + box.h / 2) * height), int((box.x + box.w / 2) * width)]
                )
                and not any(
                    box.x < x / width < box.x + box.w and box.y < y / height < box.y + box.h
                    for x, y in marker_centers
                )
            ]
        # The calibrated, high-resolution path always collects color and contour geometry.
        contours, warning = (
            component_geometry(
                rgb,
                mint,
                scale,
                live=live,
                mat=mat,
                marker_centers=marker_centers,
                describe=describe,
            )
            if not boxes or not live
            else ([], None)
        )
        if boxes:
            detected = []
            for box in boxes:
                matched = [
                    region
                    for region in contours
                    if overlap(box, region.box)[0] > 0.55 * box.w * box.h
                ]
                region = max(matched, key=lambda r: overlap(box, r.box)[0], default=None)
                collision = any(
                    intersection > 0.15 * smaller
                    for other in boxes
                    if other is not box
                    for intersection, smaller in (overlap(box, other),)
                )
                detected.append(
                    Geometry(
                        box,
                        collision or bool(region and region.collision),
                        region.length_mm if region else None,
                        region.lab if region else None,
                    )
                )
            if not live:
                detected.extend(
                    region
                    for region in contours
                    if all(
                        overlap(box, region.box)[0] < 0.2 * region.box.w * region.box.h
                        for box in boxes
                    )
                )
            contours = detected[:250]
        if live and calibration:
            contours = project_detections(contours, calibration, image.size)
        return Analyzed(
            image if live or calibration is None else Image.fromarray(rgb),
            contours,
            calibration is not None,
            "yolo-mps" if boxes else "opencv",
            warning,
        )


def project_detections(
    contours: list[Geometry], calibration: Calibration, frame_size: tuple[int, int]
) -> list[Geometry]:
    inverse = np.linalg.inv(calibration.transform)
    projected = []
    for region in contours:
        x, y, w, h = region.box.x, region.box.y, region.box.w, region.box.h
        border = np.array(
            [
                [
                    (a * calibration.width, b * calibration.height)
                    for a, b in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
                ]
            ],
            dtype=np.float32,
        )
        points = cv2.perspectiveTransform(border, inverse)[0]
        left, top = points.min(axis=0)
        right, bottom = points.max(axis=0)
        projected_box = bounded_box(
            float(left) / frame_size[0],
            float(top) / frame_size[1],
            float(right) / frame_size[0],
            float(bottom) / frame_size[1],
        )
        if projected_box:
            projected.append(replace(region, box=projected_box))
    return projected


def photo_path(storage: Path, batch_id: str) -> Path:
    return storage / "batches" / f"{batch_id}.jpg"


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temp.open("xb") as file:
            file.write(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
