from base64 import b64encode
from dataclasses import dataclass
from math import dist
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel

from .vision import Geometry, PieceShape, Vision, crop, jpeg
from .wood import WoodBackground

type Surface = Literal["wood", "mint"]
type Match = Literal["unclassified", "match", "piece", "color", "both", "uncertain"]


class RegisterBackground(BaseModel):
    type: Literal["register_background"]


@dataclass(frozen=True)
class Winner:
    region: Geometry
    count: int
    basis: tuple[bool, tuple[int, int] | None]


def shape_overlap(a: PieceShape, b: PieceShape, *, stop_at: float = 1.0) -> float:
    best = 0.0
    for turns in range(4):
        mask = np.rot90(b.mask, turns)
        union = np.count_nonzero(a.mask | mask)
        if union:
            best = max(best, np.count_nonzero(a.mask & mask) / union)
            if best >= stop_at:
                break
    return best


def relative_difference(a: float, b: float) -> float:
    return max(a, b) / min(a, b) - 1


def dimensional_differences(a: PieceShape, b: PieceShape) -> tuple[float, float]:
    return (
        relative_difference(a.short_side, b.short_side),
        relative_difference(a.long_side, b.long_side),
    )


def usable(region: Geometry) -> bool:
    return not region.collision and region.shape is not None and region.lab is not None


def matches(left: Geometry, right: Geometry) -> bool:
    a, b, color_a, color_b = left.shape, right.shape, left.lab, right.lab
    if a is None or b is None or color_a is None or color_b is None:
        return False
    return (
        a.holes == b.holes
        and max(dimensional_differences(a, b)) <= 0.10
        and dist(color_a, color_b) <= 10
        and shape_overlap(a, b, stop_at=0.80) >= 0.80
    )


def could_be_touching(region: Geometry, reference: Geometry) -> bool:
    a, b, color_a, color_b = region.shape, reference.shape, region.lab, reference.lab
    if a is None or b is None or color_a is None or color_b is None:
        return False
    return (
        1.75 <= a.area / b.area <= 2.25
        and min(dimensional_differences(a, b)) <= 0.12
        and dist(color_a, color_b) <= 10
    )


def compare(region: Geometry, reference: Geometry) -> Match:
    a, b, color_a, color_b = region.shape, reference.shape, region.lab, reference.lab
    if a is None or b is None or color_a is None or color_b is None:
        return "uncertain"
    wrong_piece = (
        max(dimensional_differences(a, b)) >= 0.16
        or a.holes != b.holes
        or shape_overlap(a, b, stop_at=0.72) < 0.72
    )
    wrong_color = dist(color_a, color_b) >= 18
    if wrong_piece:
        return "both" if wrong_color else "piece"
    return "color" if wrong_color else "uncertain"


def group_pieces(regions: list[Geometry], statuses: list[Match]) -> list[list[int]]:
    def visual_order(index: int) -> tuple[float, float, tuple[float, float, float]]:
        shape, lab = regions[index].shape, regions[index].lab
        assert shape is not None and lab is not None
        return shape.long_side, shape.short_side, lab

    groups: list[list[int]] = []
    candidates = (i for i, status in enumerate(statuses) if status == "unclassified")
    for index in sorted(candidates, key=visual_order):
        region = regions[index]
        for group in groups:
            if all(matches(region, regions[member]) for member in group):
                group.append(index)
                break
        else:
            groups.append([index])

    # A singleton with roughly twice the area of a smaller piece may be two touching copies.
    confirmed = []
    for group in groups:
        index = group[0]
        if len(group) == 1 and any(
            could_be_touching(regions[index], regions[other[0]])
            for other in groups
            if other != group
        ):
            statuses[index] = "uncertain"
        else:
            confirmed.append(group)
    return sorted(confirmed, key=len, reverse=True)


class LiveCounter:
    def __init__(self, surface: Surface = "wood") -> None:
        self.surface = surface
        self.wood = WoodBackground() if surface == "wood" else None
        self.previous: Winner | None = None
        self.previous_empty = False

    def interrupt(self) -> None:
        self.previous = None
        self.previous_empty = False

    def register_background(self) -> str | None:
        if self.wood is None:
            return "El registro de mesa vacía está disponible en Mesa de madera."
        self.wood.begin()
        self.interrupt()
        return None

    def update(self, image: Image.Image, vision: Vision) -> dict[str, object]:
        wood = self.wood
        registering = wood is not None and wood.state == "registering"
        analyzed = wood.analyze(image) if wood else vision.analyze(image, live=True, describe=True)
        background = wood.state if wood else None
        response: dict[str, object] = {
            "type": "frame",
            "surface": self.surface,
            "calibrated": analyzed.calibrated,
            "background": background,
            "status": "paused",
            "count": None,
            "representative": None,
            "thumbnail": None,
            "warning": analyzed.warning,
            "detections": [],
        }
        if analyzed.warning or registering or (wood and background != "ready"):
            self.interrupt()
            return response

        regions = analyzed.detections
        statuses: list[Match] = ["unclassified" if usable(row) else "uncertain" for row in regions]
        groups = group_pieces(regions, statuses)
        if not groups:
            self.previous = None
            if not regions:
                if self.previous_empty:
                    response.update(status="counting", count=0)
                else:
                    response["status"] = "stabilizing"
                self.previous_empty = True
            else:
                self.previous_empty = False
                response["status"] = "review"
        else:
            self.previous_empty = False
            group = groups[0]
            if len(groups) > 1 and len(groups[1]) == len(group):
                self.previous = None
                response["status"] = "tie"
            else:
                representative = group[0]
                region = regions[representative]
                winner = Winner(
                    region,
                    len(group),
                    (analyzed.calibrated, None if analyzed.calibrated else image.size),
                )
                previous, self.previous = self.previous, winner
                if (
                    previous is not None
                    and previous.count == winner.count
                    and previous.basis == winner.basis
                    and matches(previous.region, winner.region)
                ):
                    thumbnail = jpeg(crop(image, region.box, max_side=144), quality=78)
                    for index, status in enumerate(statuses):
                        if status != "uncertain":
                            statuses[index] = (
                                "match" if index in group else compare(regions[index], region)
                            )
                    response.update(
                        status="counting",
                        count=winner.count,
                        representative=representative,
                        thumbnail="data:image/jpeg;base64," + b64encode(thumbnail).decode(),
                    )
                else:
                    response["status"] = "stabilizing"

        response["detections"] = [
            {"box": row.box.model_dump(), "status": status}
            for row, status in zip(regions, statuses, strict=True)
        ]
        return response
