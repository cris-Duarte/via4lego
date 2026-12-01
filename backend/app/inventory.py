from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from .catalog import family_for, thumbnail_key
from .db import Batch, Evidence, ExpectedPart, Item, Kit, timestamp
from .schemas import Capture, Confirmation, Count, KitInput, Part, Review, Template
from .vision import crop, decode_photo, jpeg, photo_path, write_atomic


class InventoryError(Exception):
    def __init__(self, message: str, status: int = 404) -> None:
        super().__init__(message)
        self.status = status


def require_kit(session: Session, kit_id: str) -> Kit:
    if (kit := session.get(Kit, kit_id)) is None:
        raise InventoryError("Caja no encontrada")
    return kit


def expected_parts(session: Session, kit_id: str) -> list[ExpectedPart]:
    return list(session.exec(select(ExpectedPart).where(ExpectedPart.kit_id == kit_id)))


def add_kit(engine: Engine, request: KitInput, template: Template | None) -> Kit:
    kit = Kit(
        id=str(uuid4()),
        name=request.name,
        set_code=request.set_code,
        set_name=template.name if template else None,
    )
    with Session(engine, expire_on_commit=False) as session:
        session.add(kit)
        session.flush()
        if template is not None:
            session.add_all(
                [
                    ExpectedPart(
                        kit_id=kit.id,
                        number=row.part.number,
                        color_id=row.part.color_id,
                        quantity=row.quantity,
                        part_json=row.part.model_dump_json(),
                    )
                    for row in template.parts
                ]
            )
        session.commit()
    return kit


def get_batch(session: Session, batch_id: str) -> Batch:
    if (batch := session.get(Batch, batch_id)) is None:
        raise InventoryError("Lote no encontrado")
    return batch


def counted_ids(session: Session, batch_id: str) -> list[str]:
    return list(session.exec(select(Evidence.detection_id).where(Evidence.batch_id == batch_id)))


def preserve_counted(batch: Batch, review: Review, ids: list[str]) -> Review:
    if not ids or not batch.review_json:
        return review
    saved = {
        row.id: row
        for row in Review.model_validate_json(batch.review_json).rows
        if str(row.id) in ids
    }
    rows = [saved.pop(row.id, row) for row in review.rows]
    if len(rows) + len(saved) > 250:
        raise InventoryError("El lote admite hasta 250 recortes, incluidos los confirmados", 422)
    return Review(rows=[*rows, *saved.values()])


def edit_batch(engine: Engine, batch_id: str, review: Review) -> tuple[Batch, list[str]]:
    validate_rows(review)
    with Session(engine, expire_on_commit=False) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        batch = get_batch(session, batch_id)
        if batch.confirmed_at:
            raise InventoryError("Este lote ya está confirmado", 409)
        ids = counted_ids(session, batch_id)
        batch.review_json = preserve_counted(batch, review, ids).model_dump_json()
        session.commit()
        return batch, ids


def add_batch(
    engine: Engine,
    storage: Path,
    kit_id: str,
    capture: Capture,
    photo: bytes,
) -> Batch:
    batch = Batch(id=str(uuid4()), kit_id=kit_id, capture_json=capture.model_dump_json())
    with Session(engine, expire_on_commit=False) as session:
        require_kit(session, kit_id)
        path = photo_path(storage, batch.id)
        try:
            write_atomic(path, photo)
            session.add(batch)
            session.commit()
        except Exception:
            session.rollback()
            path.unlink(missing_ok=True)
            raise
    return batch


def validate_rows(review: Review) -> None:
    if len({row.id for row in review.rows}) != len(review.rows):
        raise InventoryError("Hay recortes duplicados en la revisión", 422)


def confirm_batch(
    engine: Engine, storage: Path, batch_id: str, review: Review, *, partial: bool = False
) -> Confirmation:
    with Session(engine) as session:
        session.execute(text("BEGIN IMMEDIATE"))
        batch = get_batch(session, batch_id)
        ids = counted_ids(session, batch_id)
        if batch.confirmed_at is not None:
            return Confirmation(
                batch_id=batch.id,
                accepted=batch.accepted or 0,
                confirmed_at=batch.confirmed_at,
                confirmed_ids=ids,
            )
        validate_rows(review)
        review = preserve_counted(batch, review, ids)
        remaining = [row for row in review.rows if not row.discard and str(row.id) not in ids]
        accepted = [row for row in remaining if row.part is not None and row.part.color_id >= 0]
        pending = len(remaining) > len(accepted)
        if not partial and (pending or not (accepted or ids)):
            raise InventoryError(
                "Revisá las piezas pendientes y confirmá al menos un recorte con pieza y color", 422
            )
        if pending and not accepted:
            return Confirmation(batch_id=batch.id, accepted=len(ids), confirmed_ids=ids)
        known = {
            (part.number, part.color_id): part
            for part in (
                Part.model_validate_json(row.part_json)
                for row in expected_parts(session, batch.kit_id)
            )
        }
        # Accept reviewed identities, using provider metadata from this batch and the set.
        original = Capture.model_validate_json(batch.capture_json)
        for detection in original.detections:
            for candidate in detection.candidates:
                part = candidate.part
                known.setdefault((part.number, part.color_id), part)
        source = decode_photo(photo_path(storage, batch_id).read_bytes()) if accepted else None
        written = []
        try:
            for row in accepted:
                assert row.part is not None and source is not None
                part = known.get((row.part.number, row.part.color_id)) or row.part.model_copy(
                    update={
                        "thumbnail": thumbnail_key(row.part.image_url),
                        "bl_number": None,
                        "bl_color": None,
                        "family": family_for(row.part.name, row.part.family),
                    }
                )
                statement = insert(Item).values(
                    kit_id=batch.kit_id,
                    number=part.number,
                    color_id=part.color_id,
                    quantity=1,
                    part_json=part.model_dump_json(),
                )
                upsert = statement.on_conflict_do_update(
                    index_elements=["kit_id", "number", "color_id"],
                    set_={"quantity": Item.quantity + 1},
                ).returning(col(Item.id))
                item_id = session.execute(upsert).scalar_one()
                assert item_id is not None
                relative = f"crops/{batch_id}/{row.id}.jpg"
                path = storage / relative
                write_atomic(path, jpeg(crop(source, row.box)))
                written.append(path)
                session.add(
                    Evidence(
                        item_id=item_id,
                        batch_id=batch.id,
                        detection_id=str(row.id),
                        path=relative,
                    )
                )
            batch.review_json = review.model_dump_json()
            ids.extend(str(row.id) for row in accepted)
            batch.accepted = len(ids)
            if not pending:
                batch.confirmed_at = timestamp()
            result = Confirmation(
                batch_id=batch.id,
                accepted=batch.accepted,
                added=len(accepted),
                confirmed_ids=ids,
                confirmed_at=batch.confirmed_at,
            )
            session.commit()
        except Exception:
            for path in written:
                path.unlink(missing_ok=True)
            session.rollback()
            raise
    return result


def counts(session: Session, kit_id: str) -> list[Count]:
    result: dict[tuple[str, int], Count] = {}
    for row in expected_parts(session, kit_id):
        result[row.number, row.color_id] = Count(
            part=Part.model_validate_json(row.part_json),
            expected=row.quantity,
            counted=0,
            missing=row.quantity,
        )
    crops: dict[int, list[str]] = {}
    evidence = session.exec(
        select(Evidence.item_id, Evidence.path)
        .join(Item)
        .where(Item.kit_id == kit_id)
        .order_by(col(Evidence.id))
    )
    for item_id, path in evidence:
        crops.setdefault(item_id, []).append(path)
    for item in session.exec(select(Item).where(Item.kit_id == kit_id)):
        key = item.number, item.color_id
        photos = crops.get(item.id, []) if item.id is not None else []
        if key in result:
            count = result[key]
            count.counted = item.quantity
            count.missing = max(0, (count.expected or 0) - item.quantity)
            count.crops = photos
        else:
            result[key] = Count(
                part=Part.model_validate_json(item.part_json),
                expected=None,
                missing=0,
                counted=item.quantity,
                crops=photos,
            )
    return sorted(
        result.values(),
        key=lambda row: (
            row.part.family.casefold(),
            row.part.name.casefold(),
            row.part.number,
            row.part.color_id,
        ),
    )


def completeness(rows: list[Count]) -> float | None:
    expected = sum(row.expected or 0 for row in rows)
    if not expected:
        return None
    return (expected - sum(row.missing for row in rows)) * 100 / expected


def unmapped(rows: list[Count]) -> list[Count]:
    return [
        row for row in rows if row.missing and (not row.part.bl_number or row.part.bl_color is None)
    ]
