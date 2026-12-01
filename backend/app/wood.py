from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .vision import (
    Analyzed,
    Calibration,
    InvalidPhotoError,
    Pixels,
    calibrate,
    detect_markers,
    foreground_geometry,
    project_detections,
)

LUMA_SCALE = 100 / 255


def smooth_lab(rgb: Pixels) -> Pixels:
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    return np.asarray(cv2.GaussianBlur(lab, (3, 3), 0), dtype=np.uint8)


def rectify_wood(
    image: Image.Image, *, resolution: float | None = None
) -> tuple[Pixels, Calibration]:
    frame = np.asarray(image, dtype=np.uint8)
    markers = detect_markers(frame)
    calibration = calibrate(markers, resolution=resolution)
    if not calibration:
        raise InvalidPhotoError(
            "Alineá los cuatro ArUco según la plantilla."
            if len(markers) == 4
            else "Mostrá los cuatro marcadores ArUco completos."
        )
    area = cv2.warpPerspective(
        frame, calibration.transform, (calibration.width, calibration.height)
    )
    return np.asarray(area, dtype=np.uint8), calibration


@dataclass(frozen=True)
class WoodBackground:
    lab: Pixels
    pixels_per_mm: float

    @classmethod
    def from_photo(cls, image: Image.Image) -> "WoodBackground":
        area, calibration = rectify_wood(image)
        return cls(smooth_lab(area), calibration.pixels_per_mm)

    def analyze(self, image: Image.Image) -> Analyzed:
        area, calibration = rectify_wood(image, resolution=self.pixels_per_mm)
        delta = smooth_lab(area).astype(np.float32) - self.lab
        # The median removes a uniform exposure shift while leaving the piece pixels intact.
        offset = np.median(delta[::4, ::4], axis=(0, 1))
        delta -= offset
        delta[:, :, 0] *= LUMA_SCALE
        distance_squared = np.einsum("ijk,ijk->ij", delta, delta)
        foreground = np.asarray(distance_squared > 11.0**2, dtype=np.uint8) * 255
        if (
            abs(float(offset[0])) * LUMA_SCALE > 16
            or float(np.linalg.norm(offset[1:])) > 10
            or cv2.countNonZero(foreground) > foreground.size * 0.38
        ):
            return Analyzed(
                image, [], True, "opencv", "Cambió la luz o el fondo. Volvé a registrar la mesa."
            )
        regions, warning = foreground_geometry(
            area, foreground, calibration.pixels_per_mm, live=True, describe=True
        )
        return Analyzed(
            image, project_detections(regions, calibration, image.size), True, "opencv", warning
        )
