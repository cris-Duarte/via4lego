import tempfile
from pathlib import Path

import httpx
import uvicorn

from app.config import Settings
from app.main import create_app
from app.vision import jpeg

from .fixtures import THUMB, raw_color, raw_piece, simple_photo


def fixture_catalog(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if str(request.url) == THUMB:
        return httpx.Response(200, content=jpeg(simple_photo()))
    if path.endswith("/sets/45678-1/"):
        return httpx.Response(200, json={"name": "SPIKE Prime"})
    if path.endswith("/45678-1/parts/"):
        return httpx.Response(
            200,
            json={
                "results": [
                    raw_piece(quantity=2),
                    raw_piece("76116", "Technic Control Hub", 1),
                ]
            },
        )
    if path.endswith("/colors/"):
        return httpx.Response(200, json={"results": [raw_color()]})
    if path.endswith("/part_categories/"):
        return httpx.Response(200, json={"results": [{"id": 1, "name": "Technic Axles"}]})
    return httpx.Response(404)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="via4lego-e2e-") as directory:
        settings = Settings(
            storage_dir=Path(directory),
            database_url=None,
            rebrickable_api_key="fixture",
            brickognize_enabled=False,
            yolo_weights=None,
            yolo_sha256=None,
        )
        uvicorn.run(
            create_app(settings, httpx.MockTransport(fixture_catalog)),
            host="127.0.0.1",
            port=48101,
            log_level="warning",
        )
