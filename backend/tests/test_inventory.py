import csv
import io
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.reports import missing_xml
from app.schemas import Count, Part
from app.vision import jpeg

from .fixtures import THUMB, raw_color, raw_piece, simple_photo


def open_client(tmp_path, *, transport=None, enabled=False, key=None):
    settings = Settings(
        storage_dir=tmp_path,
        database_url=None,
        brickognize_enabled=enabled,
        rebrickable_api_key=key,
        yolo_weights=None,
    )
    return TestClient(create_app(settings, transport), base_url="http://127.0.0.1")


def post_kit(client, code=None):
    response = client.post("/api/kits", json={"name": "Robótica de prueba", "set_code": code})
    assert response.status_code == 201, response.text
    return f"/api/kits/{response.json()['id']}"


def post_photo(client, kit):
    response = client.post(
        kit + "/batches", files={"photo": ("lote.jpg", jpeg(simple_photo()), "image/jpeg")}
    )
    assert response.status_code == 201, response.text
    return response.json()


def row_identity(number="32073", name="Technic Axle 5L"):
    return {"number": number, "name": name, "color_id": 0, "color_name": "Black", "family": "Ejes"}


def test_free_draft_reopens_and_concurrent_confirmation_counts_once(tmp_path):
    with open_client(tmp_path) as client:
        kit = post_kit(client)
        batch = post_photo(client, kit)
        path = "/api/batches/" + batch["id"]
        review = batch["review"]
        assert len(review["rows"]) == 2
        review["rows"][0]["part"] = row_identity()
        review["rows"][1]["discard"] = True
        assert client.put(path, json=review).status_code == 200
        assert client.get(batch["photo_url"]).status_code == 200
        assert client.get(kit).json()["total"] == 0
    with open_client(tmp_path) as client:
        assert client.get(path).json()["review"]["rows"][0]["part"]["number"] == "32073"
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(
                pool.map(lambda _: client.post(path + "/confirm", json=review), range(6))
            )
        assert all(
            result.status_code == 200 and result.json()["accepted"] == 1 for result in results
        )
        total = client.get(kit).json()
        assert total["total"] == 1 and total["completeness"] is None
        assert len(total["rows"][0]["crops"]) == 1
        assert client.get("/api/" + total["rows"][0]["crops"][0]).status_code == 200
        assert client.put(path, json=review).status_code == 409
        assert client.get(kit + "/reports/csv").status_code == 404
        assert client.get(kit + "/reports/pdf").content.startswith(b"%PDF")
    with sqlite3.connect(tmp_path / "inventory.db") as database:
        assert database.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert database.execute("SELECT count(*) FROM item_evidence_crops").fetchone() == (1,)


def rebrickable_fixture(request):
    assert request.method == "GET"
    path = request.url.path
    if str(request.url) == THUMB:
        return httpx.Response(200, content=jpeg(simple_photo()))
    if path.endswith("/45678-1/"):
        return httpx.Response(200, json={"name": "SPIKE Prime"})
    if path.endswith("/part_categories/"):
        return httpx.Response(200, json={"results": [{"id": 1, "name": "Technic Axles"}]})
    if path.endswith("/colors/"):
        return httpx.Response(200, json={"results": [raw_color()]})
    if path.endswith("/parts/") and request.url.params.get("page") == "2":
        return httpx.Response(
            200,
            json={
                "results": [
                    raw_piece(quantity=1),
                    raw_piece("999", "Motor", 1, bricklink=["999a", "999b"]),
                ],
            },
        )
    if path.endswith("/parts/"):
        return httpx.Response(
            200,
            json={
                "results": [raw_piece(), raw_piece(quantity=20, spare=True)],
                "next": "https://rebrickable.com/api/v3/lego/sets/45678-1/parts/?page=2",
            },
        )
    return httpx.Response(404)


def test_guided_pagination_cache_and_exports_agree(tmp_path):
    with open_client(
        tmp_path, transport=httpx.MockTransport(rebrickable_fixture), key="test"
    ) as client:
        kit = post_kit(client, "45678-1")
        expected = client.get(kit).json()
        assert expected["expected"] == 3
        assert expected["completeness"] == 0
        batch = post_photo(client, kit)
        review = batch["review"]
        review["rows"][0]["part"] = row_identity()
        review["rows"][1]["discard"] = True
        assert client.post("/api/batches/" + batch["id"] + "/confirm", json=review).is_success

    def unavailable(request):
        raise AssertionError(f"Offline cache should avoid {request.url.host}")

    with open_client(tmp_path, transport=httpx.MockTransport(unavailable)) as client:
        post_kit(client, "45678-1")
        data = client.get(kit).json()
        assert data["total"] == 1 and data["missing"] == 2
        assert data["completeness"] == pytest.approx(100 / 3)
        assert data["xml_unmapped"] == [{"number": "999", "color_name": "Black"}]
        csv_rows = list(csv.DictReader(io.StringIO(client.get(kit + "/reports/csv").text)))
        assert {row["Part"]: row["Quantity"] for row in csv_rows} == {"32073": "1", "999": "1"}
        xml = ElementTree.fromstring(client.get(kit + "/reports/xml").content)
        assert len(xml) == 1
        assert xml.findtext("ITEM/ITEMID") == "32073"
        assert xml.findtext("ITEM/COLOR") == "11"
        assert xml.findtext("ITEM/MINQTY") == "1"
        pdf = client.get(kit + "/reports/pdf").content
        assert pdf.startswith(b"%PDF")
        assert client.get("/api/markers.pdf").content.startswith(b"%PDF")


def test_429_keeps_the_batch_available_without_oversending(tmp_path):
    calls = 0

    def throttled(request):
        nonlocal calls
        calls += 1
        assert request.url.host == "api.brickognize.com"
        assert b'name="query_image"' in request.content
        assert b"lote.jpg" not in request.content
        return httpx.Response(429, headers={"Retry-After": "5"})

    with open_client(tmp_path, enabled=True, transport=httpx.MockTransport(throttled)) as client:
        batch = post_photo(client, post_kit(client))
        assert batch["capture"]["warning"]
        assert calls == 1
        assert all(row["part"] is None for row in batch["review"]["rows"])


def test_brickognize_suggests_only_with_matching_color(tmp_path):
    def identify(request):
        assert request.url.host == "api.brickognize.com"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "32073",
                        "name": "Technic Axle 5L",
                        "score": 0.99,
                        "type": "part",
                        "external_sites": [
                            {
                                "name": "rebrickable",
                                "url": "https://rebrickable.com/parts/32073/axle/",
                            },
                        ],
                    }
                ]
            },
        )

    with open_client(tmp_path, enabled=True, transport=httpx.MockTransport(identify)) as client:
        batch = post_photo(client, post_kit(client))
        dark, red = batch["capture"]["detections"]
        assert dark["selected"]["number"] == "32073" and dark["selected"]["color_id"] == 0
        assert red["selected"]["color_id"] == 4
        assert len(dark["candidates"]) <= 3


def test_crop_failure_rolls_back_every_count_and_allows_retry(tmp_path, monkeypatch):
    from app import inventory

    write = inventory.write_atomic
    with open_client(tmp_path) as client:
        kit = post_kit(client)
        batch = post_photo(client, kit)
        review = batch["review"]
        for row in review["rows"]:
            row["part"] = row_identity()
        calls = 0

        def fail_after_one(path, data):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated full volume")
            write(path, data)

        with monkeypatch.context() as patch:
            patch.setattr(inventory, "write_atomic", fail_after_one)
            with pytest.raises(OSError, match="simulated full volume"):
                client.post("/api/batches/" + batch["id"] + "/confirm", json=review)
        assert client.get(kit).json()["total"] == 0
        assert not list((tmp_path / "crops").rglob("*.jpg"))
        response = client.post("/api/batches/" + batch["id"] + "/confirm", json=review)
        assert response.status_code == 200
        assert client.get(kit).json()["rows"][0]["counted"] == 2


def test_xml_combines_references_with_the_same_verified_bricklink_item():
    first = Part.model_validate({**row_identity(), "bl_number": "32073", "bl_color": 11})
    second = first.model_copy(update={"number": "32073a"})
    xml = ElementTree.fromstring(
        missing_xml(
            [
                Count(part=first, expected=1, counted=0, missing=1),
                Count(part=second, expected=2, counted=0, missing=2),
            ]
        )
    )
    assert len(xml) == 1
    assert xml.findtext("ITEM/MINQTY") == "3"


def test_partial_confirmation_keeps_pending_rows_and_counts_each_crop_once(tmp_path):
    with open_client(tmp_path) as client:
        kit = post_kit(client)
        batch = post_photo(client, kit)
        review = batch["review"]
        first, second = review["rows"]
        first["part"] = row_identity()
        path = f"/api/batches/{batch['id']}"
        confirm = path + "/confirm?partial=true"
        result = client.post(confirm, json=review).json()
        assert result["added"] == result["accepted"] == 1
        assert result["confirmed_at"] is None
        assert client.post(confirm, json=review).json()["added"] == 0
        draft = client.get(path).json()
        assert draft["confirmed_ids"] == [first["id"]]
        assert draft["review"]["rows"][1]["part"] is None
        first["part"] = row_identity("3706", "Technic Axle 6L")
        saved = client.put(path, json=review).json()
        assert saved["review"]["rows"][0]["part"]["number"] == "32073"
        second["part"] = row_identity("3706", "Technic Axle 6L")
        result = client.post(confirm, json=review).json()
        assert result["added"] == 1 and result["accepted"] == 2 and result["confirmed_at"]
        assert client.get(kit).json()["total"] == 2


def test_stream_returns_overlay_and_rejects_invalid_photo(tmp_path):
    with (
        open_client(tmp_path) as client,
        client.websocket_connect("ws://127.0.0.1/ws/stream") as socket,
    ):
        socket.send_bytes(b"not a photo")
        assert "error" in socket.receive_json()
        socket.send_bytes(jpeg(simple_photo()))
        result = socket.receive_json()
        assert len(result["detections"]) == 2
        assert result["engine"] == "opencv"
