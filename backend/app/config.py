from dataclasses import dataclass
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class LanSite:
    hostname: str
    address: str
    frontend_dir: Path
    port: int = 8443

    @property
    def hosts(self) -> tuple[str, str]:
        return self.hostname, self.address

    @property
    def origins(self) -> set[str]:
        return {f"https://{host}:{self.port}" for host in self.hosts}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    storage_dir: Path = ROOT / "storage"
    database_url: str | None = None
    rebrickable_api_key: SecretStr | None = None
    brickognize_enabled: bool = True
    yolo_weights: Path | None = None
    yolo_sha256: str | None = None

    @field_validator("yolo_weights", "yolo_sha256", mode="before")
    @classmethod
    def optional_value(cls, value: object) -> object:
        return None if value == "" else value
