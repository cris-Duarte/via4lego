from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from app.config import LanSite, Settings
from app.lan import LanOptions, resolve_site
from app.main import create_app

HOST = "https://mac.local:8443"
IP_ORIGIN = "https://192.168.2.10:8443"


def test_lan_serves_app_and_preserves_host_and_origin_checks(tmp_path: Path):
    frontend = tmp_path / "dist"
    frontend.mkdir()
    (frontend / "index.html").write_text("<h1>via4lego</h1>", encoding="utf-8")
    site = LanSite("mac.local", "192.168.2.10", frontend)
    settings = Settings(storage_dir=tmp_path / "storage", database_url=None)

    with TestClient(create_app(settings, lan=site), base_url=HOST) as client:
        assert "via4lego" in client.get("/").text
        assert client.get("/api/health").json()["ready"]
        assert client.get(f"{IP_ORIGIN}/api/kits").json() == []
        assert client.get("https://external.example:8443/api/health").status_code == 400
        assert (
            client.get("/api/kits", headers={"origin": "https://external.example"}).status_code
            == 403
        )
        assert client.post("/api/kits", json={"name": "Demo"}).status_code == 403
        assert (
            client.post("/api/kits", json={"name": "Demo"}, headers={"origin": HOST}).status_code
            == 201
        )

        with client.websocket_connect(
            "wss://mac.local:8443/ws/live-count", headers={"origin": HOST}
        ) as socket:
            socket.send_bytes(b"")
            assert "error" in socket.receive_json()
        with (
            pytest.raises((WebSocketDisconnect, WebSocketDenialResponse)),
            client.websocket_connect(
                "wss://mac.local:8443/ws/live-count", headers={"origin": "https://external.example"}
            ),
        ):
            pass


def test_lan_uses_ipv4_of_wifi_device(monkeypatch):
    def value(*command: str) -> str:
        return {
            ("--get", "LocalHostName"): "Robotica",
            (
                "-listallhardwareports",
            ): "Hardware Port: Ethernet\nDevice: en0\n\nHardware Port: Wi-Fi\nDevice: en1",
            ("getifaddr", "en1"): "192.168.2.10",
        }[command[1:]]

    monkeypatch.setattr("app.lan.system_value", value)
    site = resolve_site(LanOptions(lan_host=None, _env_file=None))
    assert site.hosts == ("robotica.local", "192.168.2.10")
