from collections import deque
from dataclasses import dataclass
from math import dist
from time import monotonic
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from .vision import Analyzed, Geometry, PieceShape

type Match = Literal["unclassified", "match", "piece", "color", "both", "uncertain"]


class ReferenceSelection(BaseModel):
    type: Literal["select_reference"]
    frame_id: int = Field(ge=1)
    index: int = Field(ge=0)


@dataclass(frozen=True)
class Frame:
    id: int
    received_at: float
    calibrated: bool
    size: tuple[int, int]
    pieces: list[Geometry]
    usable: bool


@dataclass(frozen=True)
class Reference:
    shape: PieceShape
    lab: tuple[float, float, float]
    calibrated: bool
    size: tuple[int, int]


def shape_overlap(a: PieceShape, b: PieceShape) -> float:
    # The bounding rectangle can choose either axis for symmetric outlines.
    best = 0.0
    for turns in range(4):
        mask = np.rot90(b.mask, turns)
        union = np.count_nonzero(a.mask | mask)
        if union:
            best = max(best, np.count_nonzero(a.mask & mask) / union)
    return best


def relative_difference(a: float, b: float) -> float:
    return max(a, b) / min(a, b) - 1


def classify(region: Geometry, reference: Reference | None) -> Match:
    shape, lab = region.shape, region.lab
    if region.collision or shape is None or lab is None:
        return "uncertain"
    if reference is None:
        return "unclassified"
    sample = reference.shape
    delta = dist(lab, reference.lab)
    short_diff = relative_difference(shape.short_side, sample.short_side)
    long_diff = relative_difference(shape.long_side, sample.long_side)
    max_diff = max(short_diff, long_diff)
    # A double-width or double-length region can be two copies touching along an edge.
    if (
        1.75 <= shape.area / sample.area <= 2.25
        and min(short_diff, long_diff) <= 0.12
        and delta <= 10
    ):
        return "uncertain"
    overlap = shape_overlap(shape, sample)
    wrong_piece = max_diff >= 0.16 or overlap < 0.72 or shape.holes != sample.holes
    wrong_color = delta >= 18
    if wrong_piece:
        return "both" if wrong_color else "piece"
    if wrong_color:
        return "color"
    if max_diff <= 0.10 and overlap >= 0.80 and delta <= 10:
        return "match"
    return "uncertain"


class LiveCounter:
    def __init__(self) -> None:
        self.reference: Reference | None = None
        self.recent: deque[Frame] = deque(maxlen=24)
        self.last_frame = 0
        self.previous_count: int | None = None
        self.count: int | None = None

    def interrupt(self) -> None:
        self.previous_count = None
        self.count = None
        self.recent.clear()

    def select(self, request: ReferenceSelection) -> str | None:
        frame = next((entry for entry in self.recent if entry.id == request.frame_id), None)
        if (
            frame is None
            or monotonic() - frame.received_at > 1.5
            or not frame.usable
            or request.index >= len(frame.pieces)
        ):
            return "La imagen cambió. Volvé a tocar la pieza de referencia."
        region = frame.pieces[request.index]
        if region.collision or region.shape is None or region.lab is None:
            return "Separá la pieza y volvé a elegirla."
        self.reference = Reference(region.shape, region.lab, frame.calibrated, frame.size)
        self.interrupt()
        return None

    def update(self, analyzed: Analyzed) -> dict[str, object]:
        self.last_frame += 1
        warning = None
        if analyzed.warning:
            warning = (
                "Dividí las piezas en tandas más chicas."
                if analyzed.detections
                else "Enfocá el tapete menta con luz uniforme."
            )
        size = analyzed.image.size
        reference = self.reference
        compatible = reference is None or (
            reference.calibrated == analyzed.calibrated
            and (analyzed.calibrated or reference.size == size)
        )
        if warning is None and not compatible:
            warning = "Cambió el encuadre o la calibración. Podés elegir una referencia nueva."
        usable = analyzed.warning is None
        statuses = (
            [classify(row, reference if compatible else None) for row in analyzed.detections]
            if usable
            else []
        )
        if not usable:
            self.interrupt()
        elif warning or reference is None:
            self.previous_count = None
            self.count = None
        else:
            matches = statuses.count("match")
            if matches == self.previous_count:
                self.count = matches
            self.previous_count = matches
        self.recent.append(
            Frame(
                self.last_frame, monotonic(), analyzed.calibrated, size, analyzed.detections, usable
            )
        )
        return {
            "type": "frame",
            "frame_id": self.last_frame,
            "calibrated": analyzed.calibrated,
            "reference_active": reference is not None,
            "count": self.count,
            "warning": warning,
            "detections": [
                {"box": row.box.model_dump(), "status": status}
                for row, status in zip(analyzed.detections, statuses, strict=False)
            ],
        }
