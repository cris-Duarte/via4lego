"""Evaluate labeled physical batches and report the PLAN.md targets."""

import argparse
import json
import tempfile
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from .config import Settings
from .main import create_app
from .schemas import Box, Capture, Detection, Part, ReviewRow
from .vision import Vision, decode_photo, jpeg, overlap

MANIFEST = Path(__file__).resolve().parents[1] / "tests" / "golden_batches" / "manifest.json"
AXLES = {"32073": 40.0, "3706": 48.0}


class Label(BaseModel):
    number: str
    name: str
    color_id: int
    color_name: str
    box: Box


class LabeledBatch(BaseModel):
    image: str
    set_code: str
    pieces: list[Label] = Field(min_length=1)


class GoldenDataset(BaseModel):
    batches: list[LabeledBatch] = Field(min_length=12, max_length=12)


def iou(a: Box, b: Box) -> float:
    area, _ = overlap(a, b)
    return area / (a.w * a.h + b.w * b.h - area)


def associate(capture: Capture, labels: list[Label]) -> dict[int, Detection]:
    used: set[int] = set()
    matched: dict[int, Detection] = {}
    pairs = [
        (iou(detection.box, label.box), detection_index, label_index)
        for detection_index, detection in enumerate(capture.detections)
        for label_index, label in enumerate(labels)
    ]
    for agreement, detection_index, label_index in sorted(pairs, reverse=True):
        if agreement < 0.5:
            break
        if detection_index not in used and label_index not in matched:
            used.add(detection_index)
            matched[label_index] = capture.detections[detection_index]
    return matched


def score(
    capture: Capture, labels: list[Label], matched: dict[int, Detection]
) -> tuple[int, int, set[str], set[str]]:
    correct = 0
    tested_axles: set[str] = set()
    failed_axles: set[str] = set()
    for index, label in enumerate(labels):
        detection = matched.get(index)
        first = detection.candidates[0].part if detection and detection.candidates else None
        correct += int(
            first is not None and (first.number, first.color_id) == (label.number, label.color_id)
        )
        if label.number in AXLES:
            tested_axles.add(label.number)
            length = detection.length_mm if detection else None
            if (
                first is None
                or first.number != label.number
                or length is None
                or abs(length - AXLES[label.number]) > 2.5
            ):
                failed_axles.add(label.number)
    total = len(labels) + len(capture.detections) - len(matched)
    return correct, total, tested_axles, failed_axles


def payload(response: httpx.Response) -> dict[str, Any]:
    if not response.is_success:
        raise SystemExit(f"HTTP {response.status_code} · {response.text}")
    data = response.json()
    if not isinstance(data, dict):
        raise SystemExit("Respuesta inesperada durante el benchmark")
    return data


def run(manifest: Path) -> int:
    dataset = GoldenDataset.model_validate_json(manifest.read_bytes())
    if not {"45678-1", "45544-1"} <= {batch.set_code for batch in dataset.batches}:
        raise SystemExit("Incluí fotos de los sets 45678-1 y 45544-1")
    if len({batch.image for batch in dataset.batches}) != 12:
        raise SystemExit("Cada lote de calibración requiere una foto distinta")
    images = [(manifest.parent / batch.image).read_bytes() for batch in dataset.batches]
    current = Settings()
    if not current.brickognize_enabled:
        raise SystemExit("Activá BRICKOGNIZE_ENABLED para evaluar el reconocimiento híbrido")
    with tempfile.TemporaryDirectory(prefix="via4lego-benchmark-") as work:
        storage = Path(work)
        settings = current.model_copy(update={"storage_dir": storage, "database_url": None})
        service = create_app(settings)
        with TestClient(service, base_url="http://127.0.0.1") as client:
            kits = {
                code: payload(
                    client.post(
                        "/api/kits",
                        json={
                            "name": f"Regresión {code}",
                            "set_code": code,
                        },
                    )
                )["id"]
                for code in dict.fromkeys(batch.set_code for batch in dataset.batches)
            }
            correct = total = 0
            seen: set[str] = set()
            failures: set[str] = set()
            models: set[str] = set()
            for sample, image in zip(dataset.batches, images, strict=True):
                result = payload(
                    client.post(
                        f"/api/kits/{kits[sample.set_code]}/batches",
                        files={"photo": ("lote.jpg", image, "image/jpeg")},
                    )
                )
                capture = Capture.model_validate(result["capture"])
                models.add(capture.engine)
                if not capture.calibrated:
                    print(f"Sin calibración ArUco en {sample.image}")
                associated = associate(capture, sample.pieces)
                matched, measured, tested, failed = score(capture, sample.pieces, associated)
                correct += matched
                total += measured
                seen.update(tested)
                failures.update(failed)
                rows = [
                    ReviewRow(
                        id=detection.id,
                        box=detection.box,
                        part=Part(
                            number=label.number,
                            name=label.name,
                            color_id=label.color_id,
                            color_name=label.color_name,
                        ),
                    )
                    for index, detection in associated.items()
                    for label in (sample.pieces[index],)
                ]
                if rows:
                    payload(
                        client.post(
                            f"/api/batches/{result['id']}/confirm",
                            json={"rows": [row.model_dump(mode="json") for row in rows]},
                        )
                    )
            # Reuse the detector for 13 additional frames without re-uploading the crops.
            vision: Vision = service.state.vision
            for i in range(25 - len(images)):
                analyzed = vision.analyze(decode_photo(images[i % len(images)]))
                models.add(analyzed.engine)
            memory_gb = None
            if "yolo-mps" in models:
                import torch

                torch.mps.synchronize()
                memory_gb = torch.mps.driver_allocated_memory() / 1_000_000_000
            preview = [jpeg(decode_photo(image, 960), 67) for image in images]
            with client.websocket_connect("ws://127.0.0.1/ws/stream") as websocket:
                websocket.send_bytes(preview[0])
                websocket.receive_json()
                start = perf_counter()
                for i in range(120):
                    websocket.send_bytes(preview[i % len(preview)])
                    result = websocket.receive_json()
                    if "error" in result:
                        raise SystemExit(result["error"])
                fps = 120 / (perf_counter() - start)
            report = f"/api/kits/{kits['45678-1']}/reports/pdf"
            client.get(report).raise_for_status()
            start = perf_counter()
            client.get(report).raise_for_status()
            pdf_seconds = perf_counter() - start
    accuracy = correct / total
    axles_ok = seen == AXLES.keys() and not failures
    summary = {
        "reconocimiento": round(accuracy, 4),
        "ejes_5L_6L": axles_ok,
        "motores_de_vision": sorted(models),
        "fps_websocket_asgi": round(fps, 2),
        "mps_gb_tras_25_lotes": round(memory_gb, 3) if memory_gb is not None else None,
        "pdf_segundos": round(pdf_seconds, 3),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(
        not (
            accuracy > 0.95
            and axles_ok
            and fps >= 35
            and models == {"yolo-mps"}
            and memory_gb is not None
            and memory_gb < 3.5
            and pdf_seconds < 1.0
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    args = parser.parse_args()
    if not args.manifest.is_file():
        print(f"Validación física pendiente. Falta el manifiesto de 12 lotes en {args.manifest}")
        return 2
    return run(args.manifest)


if __name__ == "__main__":
    raise SystemExit(main())
