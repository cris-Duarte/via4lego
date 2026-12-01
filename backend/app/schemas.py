from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

PartNumber = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[\w.:-]{1,64}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
ColorId = Annotated[int, Field(ge=-1, le=100_000)]


class Box(BaseModel):
    x: float = Field(ge=0, lt=1)
    y: float = Field(ge=0, lt=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def within_image(self) -> "Box":
        if self.x + self.w > 1.000001 or self.y + self.h > 1.000001:
            raise ValueError("El recorte excede la imagen")
        return self


class Part(BaseModel):
    number: PartNumber
    name: Label
    color_id: ColorId
    color_name: Label
    family: Label = "Otras piezas"
    rgb: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{6}$")
    image_url: str | None = None
    thumbnail: str | None = None
    bl_number: str | None = None
    bl_color: int | None = None


class Expected(BaseModel):
    part: Part
    quantity: int = Field(gt=0)


class Template(BaseModel):
    name: Label
    parts: list[Expected] = Field(min_length=1)


class Candidate(BaseModel):
    part: Part
    score: float = Field(ge=0, le=1)


class Detection(BaseModel):
    id: UUID
    box: Box
    collision: bool
    length_mm: float | None = None
    candidates: list[Candidate] = Field(default_factory=list)
    selected: Part | None = None


class Capture(BaseModel):
    width: int
    height: int
    calibrated: bool
    engine: str
    detections: list[Detection]
    warning: str | None = None


class ReviewRow(BaseModel):
    id: UUID
    box: Box
    part: Part | None = None
    discard: bool = False


class Review(BaseModel):
    rows: list[ReviewRow] = Field(max_length=250)


class Confirmation(BaseModel):
    batch_id: str
    accepted: int
    added: int = 0
    confirmed_at: str | None = None
    confirmed_ids: list[str] = Field(default_factory=list)


class KitInput(BaseModel):
    name: Label
    set_code: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{3,10}-[0-9]{1,3}$")
        ]
        | None
    ) = None


class Count(BaseModel):
    part: Part
    expected: int | None
    counted: int
    missing: int
    crops: list[str] = Field(default_factory=list)
