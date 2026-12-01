from time import monotonic
from typing import Literal

import cv2
import numpy as np
from PIL import Image

from .vision import (
    Analyzed,
    Pixels,
    calibrate,
    detect_markers,
    foreground_geometry,
    project_detections,
)

type BackgroundState = Literal["needs_registration", "registering", "ready"]

WOOD_PIXELS_PER_MM = 2.0
REGISTRATION_FRAMES = 6
REGISTRATION_TIMEOUT = 4.0
LUMA_SCALE = 100 / 255


def smooth_lab(rgb: Pixels) -> Pixels:
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    return np.asarray(cv2.GaussianBlur(lab, (3, 3), 0), dtype=np.uint8)


class WoodBackground:
    def __init__(self) -> None:
        self.background: Pixels | None = None
        self.samples: list[Pixels] = []
        self.started: float | None = None

    @property
    def state(self) -> BackgroundState:
        if self.started is not None:
            return "registering"
        return "ready" if self.background is not None else "needs_registration"

    def begin(self) -> None:
        self.samples.clear()
        self.started = monotonic()

    def _completion_warning(self) -> str | None:
        if self.started is None or monotonic() - self.started <= REGISTRATION_TIMEOUT:
            return None
        self.started = None
        self.samples.clear()
        return "La mesa cambió durante el registro. Despejala y volvé a registrar."

    def _record(self, lab: Pixels) -> None:
        if self.samples:
            diff = cv2.absdiff(lab[::4, ::4], self.samples[-1][::4, ::4])
            if float(np.mean(np.max(diff, axis=2) > 13)) > 0.02:
                self.samples.clear()
        self.samples.append(lab)
        if len(self.samples) == REGISTRATION_FRAMES:
            self.background = np.asarray(np.median(self.samples, axis=0), dtype=np.uint8)
            self.samples.clear()
            self.started = None

    def analyze(self, image: Image.Image) -> Analyzed:
        frame = np.asarray(image, dtype=np.uint8)
        markers = detect_markers(frame)
        calibration = calibrate(markers, resolution=WOOD_PIXELS_PER_MM)
        expired = self._completion_warning()
        if not calibration:
            self.samples.clear()
            text = expired or (
                "Alineá los cuatro ArUco según la plantilla."
                if len(markers) == 4
                else "Mostrá los cuatro marcadores ArUco completos."
            )
            return Analyzed(image, [], False, "opencv", text)
        if expired:
            return Analyzed(image, [], True, "opencv", expired)
        if self.background is None and self.started is None:
            return Analyzed(image, [], True, "opencv", None)
        area = np.asarray(
            cv2.warpPerspective(
                frame,
                calibration.transform,
                (calibration.width, calibration.height),
            ),
            dtype=np.uint8,
        )
        lab = smooth_lab(area)
        if self.started is not None:
            self._record(lab)
            return Analyzed(image, [], True, "opencv", None)

        assert self.background is not None
        delta = lab.astype(np.float32) - self.background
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
