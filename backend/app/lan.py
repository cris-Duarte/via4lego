import re
import ssl
import subprocess
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

import uvicorn
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .config import ROOT, LanSite
from .main import create_app

PRIVATE_RANGES = tuple(
    IPv4Network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


class LanOptions(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_prefix="VIA4LEGO_", extra="ignore"
    )

    lan_host: str | None = None
    tls_cert: Path = ROOT / "storage" / "tls" / "lan-cert.pem"
    tls_key: Path = ROOT / "storage" / "tls" / "lan-key.pem"

    @field_validator("lan_host", mode="before")
    @classmethod
    def empty_hostname(cls, value: object) -> object:
        return None if value == "" else value


def system_value(*command: str) -> str:
    try:
        return subprocess.check_output(
            command, text=True, stderr=subprocess.DEVNULL, timeout=5
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def wifi_address() -> str:
    ports = system_value("/usr/sbin/networksetup", "-listallhardwareports")
    device = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\nDevice: (\w+)", ports, re.IGNORECASE)
    raw_address = system_value("/usr/sbin/ipconfig", "getifaddr", device[1]) if device else ""
    try:
        address = IPv4Address(raw_address)
    except ValueError:
        raise ValueError("Conectá el Mac por Wi-Fi para iniciar via4lego en la red.") from None
    if not any(address in network for network in PRIVATE_RANGES):
        raise ValueError("El modo LAN requiere una dirección IPv4 privada en Wi-Fi.")
    return str(address)


def resolve_site(options: LanOptions) -> LanSite:
    hostname = options.lan_host or system_value("/usr/sbin/scutil", "--get", "LocalHostName")
    if not hostname:
        raise ValueError("Configurá VIA4LEGO_LAN_HOST con el nombre local del Mac.")
    if not hostname.lower().endswith(".local"):
        hostname += ".local"
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local", hostname, re.IGNORECASE):
        raise ValueError("VIA4LEGO_LAN_HOST debe ser un nombre local del tipo Mac.local.")
    return LanSite(hostname.lower(), wifi_address(), ROOT / "frontend" / "dist")


def main() -> None:
    try:
        options = LanOptions()
        site = resolve_site(options)
        for origin in (f"https://{host}:{site.port}" for host in site.hosts):
            print(f"via4lego en Wi-Fi · {origin}", flush=True)
        if not (site.frontend_dir / "index.html").is_file():
            raise ValueError("Compilá la interfaz con mise run lan.")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        try:
            context.load_cert_chain(options.tls_cert, options.tls_key)
        except OSError as exc:
            raise ValueError(
                f"Prepará el certificado HTTPS para {site.hostname} y {site.address}. "
                "Consultá la sección Acceso por Wi-Fi del README."
            ) from exc
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    uvicorn.run(
        create_app(lan=site),
        host=site.address,
        port=site.port,
        ssl_certfile=str(options.tls_cert),
        ssl_keyfile=str(options.tls_key),
        proxy_headers=False,
        ws_max_size=1_000_000,
    )


if __name__ == "__main__":
    main()
