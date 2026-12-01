import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from alembic import command
from alembic.config import Config
from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import PlainTextResponse

from .catalog import Catalog, CatalogError, normalize, rank
from .config import LanSite, Settings
from .db import Batch, Evidence, Kit, make_engine
from .inventory import (
    InventoryError,
    add_batch,
    add_kit,
    completeness,
    confirm_batch,
    counted_ids,
    counts,
    edit_batch,
    expected_parts,
    get_batch,
    require_kit,
    unmapped,
)
from .live_count import LiveCounter, RegisterBackground, Surface
from .reports import catalog_pdf, markers_pdf, missing_csv, missing_xml
from .schemas import Capture, Confirmation, Detection, KitInput, Part, Review, ReviewRow
from .vision import (
    MAX_UPLOAD,
    Analyzed,
    InvalidPhotoError,
    Vision,
    crop,
    decode_photo,
    jpeg,
    photo_path,
)

log = logging.getLogger(__name__)
ORIGINS = {
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
}


def migrate(engine: Engine) -> None:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def kit_json(kit: Kit) -> dict[str, str | None]:
    return {
        "id": kit.id,
        "name": kit.name,
        "set_code": kit.set_code,
        "set_name": kit.set_name,
        "created_at": kit.created_at,
    }


def batch_json(batch: Batch, confirmed_ids: list[str] | None = None) -> dict[str, object]:
    capture = Capture.model_validate_json(batch.capture_json)
    review = (
        Review.model_validate_json(batch.review_json)
        if batch.review_json
        else Review(
            rows=[
                ReviewRow(id=row.id, box=row.box, part=row.selected) for row in capture.detections
            ]
        )
    )
    return {
        "id": batch.id,
        "kit_id": batch.kit_id,
        "created_at": batch.created_at,
        "confirmed_at": batch.confirmed_at,
        "accepted": batch.accepted,
        "confirmed_ids": confirmed_ids or [],
        "photo_url": f"/api/batches/{batch.id}/photo",
        "capture": capture.model_dump(mode="json"),
        "review": review.model_dump(mode="json"),
    }


async def recognize(catalog: Catalog, analyzed: Analyzed, expected: list[Part]) -> Capture:
    palette = (
        await catalog.colors()
        if analyzed.detections and catalog.settings.brickognize_enabled
        else []
    )

    def crops() -> list[bytes]:
        return [
            jpeg(crop(analyzed.image, row.box)) if not row.collision else b""
            for row in analyzed.detections
        ]

    prepared = await run_in_threadpool(crops) if palette else [b""] * len(analyzed.detections)
    needs_review = False
    detections = [
        Detection(id=uuid4(), box=row.box, collision=row.collision, length_mm=row.length_mm)
        for row in analyzed.detections
    ]

    async def recognize_one(index: int, image: bytes) -> None:
        nonlocal needs_review
        geometry = analyzed.detections[index]
        try:
            hits = await catalog.identify(image)
            candidates = (
                rank(hits, expected, palette, geometry.lab, geometry.length_mm) if hits else []
            )
        except CatalogError:
            needs_review = True
            return
        first = candidates[0] if candidates else None
        selected = None
        if (
            first is not None
            and first.score > 0.85
            and first.part.color_id >= 0
            and not geometry.collision
            and (len(candidates) < 2 or first.score - candidates[1].score >= 0.06)
        ):
            selected = first.part
        detections[index].candidates = candidates
        detections[index].selected = selected

    try:
        async with asyncio.timeout(25):
            await asyncio.gather(
                *(recognize_one(index, row) for index, row in enumerate(prepared) if row)
            )
    except TimeoutError:
        needs_review = True
    warnings = []
    if analyzed.warning:
        warnings.append(analyzed.warning)
    if needs_review:
        warnings.append(
            "Brickognize no completó algunas consultas. Revisá esas piezas manualmente."
        )
    return Capture(
        width=analyzed.image.width,
        height=analyzed.image.height,
        calibrated=analyzed.calibrated,
        engine=analyzed.engine,
        detections=detections,
        warning=" ".join(warnings) or None,
    )


def create_app(
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    *,
    lan: LanSite | None = None,
) -> FastAPI:
    configuration = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(configuration)
        try:
            await run_in_threadpool(migrate, engine)
            async with httpx.AsyncClient(
                timeout=7.0,
                transport=transport,
                follow_redirects=False,
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=10),
            ) as client:
                application.state.engine = engine
                application.state.catalog = Catalog(configuration, client)
                application.state.vision = Vision(configuration)
                application.state.inference = asyncio.Semaphore(1)
                yield
        finally:
            engine.dispose()

    application = FastAPI(title="via4lego", version="0.1.0", lifespan=lifespan)
    hosts = lan.hosts if lan else ("127.0.0.1", "localhost")
    origins = lan.origins if lan else ORIGINS
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    storage = configuration.storage_dir

    def allowed_origin(origin: str | None) -> bool:
        return (lan is None) if origin is None else origin in origins

    @application.middleware("http")
    async def local_origin(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        origin = request.headers.get("origin")
        writes = request.method not in ("GET", "HEAD", "OPTIONS")
        if (writes or (lan and origin is not None)) and not allowed_origin(origin):
            return PlainTextResponse("Origen no permitido", 403)
        return await call_next(request)

    @application.exception_handler(InventoryError)
    @application.exception_handler(CatalogError)
    async def domain_error(_request: Request, exc: InventoryError | CatalogError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @application.get("/api/health")
    def health(request: Request) -> dict[str, object]:
        catalog: Catalog = request.app.state.catalog
        return {
            "ready": True,
            "rebrickable": catalog.configured(configuration),
            "brickognize": configuration.brickognize_enabled,
        }

    @application.get("/api/kits")
    def kits(request: Request) -> list[dict[str, str | None]]:
        with Session(request.app.state.engine) as session:
            return [
                kit_json(kit)
                for kit in session.exec(select(Kit).order_by(col(Kit.created_at).desc()))
            ]

    @application.post("/api/kits", status_code=201)
    async def create_kit(
        request: Request,
        payload: KitInput,
        background: BackgroundTasks,
    ) -> dict[str, str | None]:
        catalog: Catalog = request.app.state.catalog
        template = await catalog.template(payload.set_code) if payload.set_code else None
        kit = await run_in_threadpool(add_kit, request.app.state.engine, payload, template)
        if template:
            background.add_task(catalog.cache_thumbnails, [row.part for row in template.parts])
        return kit_json(kit)

    @application.get("/api/kits/{kit_id}")
    def get_kit(kit_id: UUID, request: Request) -> dict[str, object]:
        with Session(request.app.state.engine) as session:
            session.execute(text("BEGIN"))
            kit = require_kit(session, str(kit_id))
            rows = counts(session, kit.id)
            batches = session.exec(
                select(Batch).where(Batch.kit_id == kit.id).order_by(col(Batch.created_at).desc())
            )
            return {
                **kit_json(kit),
                "rows": [row.model_dump() for row in rows],
                "completeness": completeness(rows),
                "total": sum(row.counted for row in rows),
                "expected": sum(row.expected or 0 for row in rows) if kit.set_code else None,
                "missing": sum(row.missing for row in rows),
                "xml_unmapped": [
                    {
                        "number": row.part.number,
                        "color_name": row.part.color_name,
                    }
                    for row in unmapped(rows)
                ],
                "batches": [
                    {
                        "id": batch.id,
                        "created_at": batch.created_at,
                        "confirmed_at": batch.confirmed_at,
                        "accepted": batch.accepted,
                    }
                    for batch in batches
                ],
            }

    @application.get("/api/colors")
    async def get_colors(request: Request) -> list[dict[str, object]]:
        catalog: Catalog = request.app.state.catalog
        return [color.model_dump() for color in await catalog.colors() if color.id >= 0]

    @application.get("/api/kits/{kit_id}/parts")
    async def part_search(
        kit_id: UUID,
        request: Request,
        background: BackgroundTasks,
        q: Annotated[str, Query(min_length=2, max_length=80)],
    ) -> dict[str, object]:
        def local_matches() -> list[Part]:
            with Session(request.app.state.engine) as session:
                kit = require_kit(session, str(kit_id))
                return [
                    row.part
                    for row in counts(session, kit.id)
                    if normalize(q) in (normalize(row.part.number) + normalize(row.part.name))
                ][:15]

        catalog: Catalog = request.app.state.catalog
        parts = await run_in_threadpool(local_matches)
        if parts:
            return {"parts": parts}
        try:
            found = await catalog.search(q)
            background.add_task(catalog.cache_thumbnails, found)
            return {"parts": found}
        except CatalogError as exc:
            return {"parts": [], "warning": str(exc)}

    @application.post("/api/kits/{kit_id}/batches", status_code=201)
    async def capture_batch(
        kit_id: UUID,
        request: Request,
        background: BackgroundTasks,
        photo: Annotated[UploadFile, File()],
    ) -> dict[str, object]:
        def references() -> list[Part]:
            with Session(request.app.state.engine) as session:
                kit = require_kit(session, str(kit_id))
                return [
                    Part.model_validate_json(row.part_json)
                    for row in expected_parts(session, kit.id)
                ]

        expected = await run_in_threadpool(references)
        raw = await photo.read(MAX_UPLOAD + 1)
        await photo.close()
        vision: Vision = request.app.state.vision
        catalog: Catalog = request.app.state.catalog

        def analyze() -> Analyzed:
            return vision.analyze(decode_photo(raw))

        try:
            async with request.app.state.inference:
                analyzed = await run_in_threadpool(analyze)
        except InvalidPhotoError as exc:
            raise HTTPException(422, str(exc)) from exc
        capture = await recognize(catalog, analyzed, expected)
        batch = await run_in_threadpool(
            add_batch,
            request.app.state.engine,
            storage,
            str(kit_id),
            capture,
            await run_in_threadpool(jpeg, analyzed.image),
        )
        background.add_task(
            catalog.cache_thumbnails,
            [
                candidate.part
                for detection in capture.detections
                for candidate in detection.candidates
            ],
        )
        return batch_json(batch)

    @application.get("/api/batches/{batch_id}")
    def batch_detail(batch_id: UUID, request: Request) -> dict[str, object]:
        with Session(request.app.state.engine) as session:
            session.execute(text("BEGIN"))
            return batch_json(
                get_batch(session, str(batch_id)), counted_ids(session, str(batch_id))
            )

    @application.put("/api/batches/{batch_id}")
    def save_review(batch_id: UUID, request: Request, review: Review) -> dict[str, object]:
        batch, ids = edit_batch(request.app.state.engine, str(batch_id), review)
        return batch_json(batch, ids)

    @application.post("/api/batches/{batch_id}/confirm")
    def confirm(
        batch_id: UUID, request: Request, review: Review, partial: bool = False
    ) -> Confirmation:
        return confirm_batch(
            request.app.state.engine, storage, str(batch_id), review, partial=partial
        )

    @application.get("/api/batches/{batch_id}/photo")
    def batch_photo(batch_id: UUID, request: Request) -> FileResponse:
        with Session(request.app.state.engine) as session:
            get_batch(session, str(batch_id))
        path = photo_path(storage, str(batch_id))
        if not path.is_file():
            raise InventoryError("Foto no disponible")
        return FileResponse(path, media_type="image/jpeg")

    @application.get("/api/crops/{batch_id}/{detection_id}.jpg")
    def evidence_photo(batch_id: UUID, detection_id: UUID, request: Request) -> FileResponse:
        with Session(request.app.state.engine) as session:
            evidence = session.exec(
                select(Evidence).where(
                    Evidence.batch_id == str(batch_id),
                    Evidence.detection_id == str(detection_id),
                )
            ).first()
            if not evidence or not (storage / evidence.path).is_file():
                raise InventoryError("Recorte no encontrado")
            return FileResponse(storage / evidence.path, media_type="image/jpeg")

    @application.get("/api/thumbs/{key}.jpg")
    def thumbnail(key: str) -> FileResponse:
        path = storage / "official_thumbs" / f"{key}.jpg"
        if not re.fullmatch(r"[a-f0-9]{64}", key) or not path.is_file():
            raise InventoryError("Miniatura no disponible")
        return FileResponse(
            path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"}
        )

    @application.get("/api/markers.pdf")
    def markers() -> Response:
        return Response(
            markers_pdf(),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="via4lego-marcadores.pdf"'},
        )

    @application.get("/api/kits/{kit_id}/reports/{format}")
    def report(kit_id: UUID, format: str, request: Request) -> Response:
        with Session(request.app.state.engine) as session:
            session.execute(text("BEGIN"))
            kit = require_kit(session, str(kit_id))
            rows = counts(session, kit.id)
        if format == "pdf":
            content: str | bytes = catalog_pdf(kit, rows, storage)
            media, filename = "application/pdf", "catalogo.pdf"
        elif format == "csv" and kit.set_code:
            content = missing_csv(rows)
            media, filename = "text/csv", "faltantes-rebrickable.csv"
        elif format == "xml" and kit.set_code:
            content = missing_xml(rows)
            media, filename = "application/xml", "faltantes-bricklink.xml"
        else:
            raise InventoryError("Exportación no disponible")
        return Response(
            content,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    @application.websocket("/ws/stream")
    async def stream(socket: WebSocket) -> None:
        origin = socket.headers.get("origin")
        if not allowed_origin(origin):
            await socket.close(code=1008)
            return
        await socket.accept()
        vision: Vision = socket.app.state.vision

        def preview(data: bytes) -> Analyzed:
            return vision.analyze(decode_photo(data, 960), live=True)

        try:
            while True:
                frame = await socket.receive_bytes()
                if len(frame) > 1_000_000:
                    await socket.send_json({"error": "El fotograma excede 1 MB"})
                    continue
                try:
                    async with socket.app.state.inference:
                        analyzed = await run_in_threadpool(preview, frame)
                except InvalidPhotoError as exc:
                    await socket.send_json({"error": str(exc)})
                    continue
                await socket.send_json(
                    {
                        "calibrated": analyzed.calibrated,
                        "engine": analyzed.engine,
                        "detections": [
                            {
                                "box": row.box.model_dump(),
                                "collision": row.collision,
                            }
                            for row in analyzed.detections
                        ],
                    }
                )
        except WebSocketDisconnect:
            return

    @application.websocket("/ws/live-count")
    async def live_count(socket: WebSocket, surface: Surface = "wood") -> None:
        origin = socket.headers.get("origin")
        if not allowed_origin(origin):
            await socket.close(code=1008)
            return
        await socket.accept()
        vision: Vision = socket.app.state.vision
        counter = LiveCounter(surface)

        def analyze(data: bytes) -> dict[str, object]:
            return counter.update(decode_photo(data, 960), vision)

        with suppress(WebSocketDisconnect):
            while True:
                message = await socket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if (command_text := message.get("text")) is not None:
                    try:
                        RegisterBackground.model_validate_json(command_text)
                        error = counter.register_background()
                    except ValidationError:
                        error = "No se pudo registrar la superficie."
                    await socket.send_json({"type": "background", "error": error})
                    continue
                frame = message.get("bytes") or b""
                if len(frame) > 1_000_000:
                    counter.interrupt()
                    await socket.send_json({"error": "El fotograma excede 1 MB"})
                    continue
                try:
                    async with socket.app.state.inference:
                        response = await run_in_threadpool(analyze, frame)
                except InvalidPhotoError as exc:
                    counter.interrupt()
                    await socket.send_json({"error": str(exc)})
                    continue
                await socket.send_json(response)

    if lan:
        application.mount("/", StaticFiles(directory=lan.frontend_dir, html=True), name="frontend")
    return application


app = create_app()
