from datetime import UTC, datetime

from sqlalchemy import UniqueConstraint, event
from sqlalchemy.engine import Engine
from sqlmodel import Field, SQLModel, create_engine

from .config import Settings


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Kit(SQLModel, table=True):
    __tablename__ = "kits"
    id: str = Field(primary_key=True)
    name: str
    set_code: str | None = None
    set_name: str | None = None
    created_at: str = Field(default_factory=timestamp)


class ExpectedPart(SQLModel, table=True):
    __tablename__ = "kit_expected_parts"
    __table_args__ = (UniqueConstraint("kit_id", "number", "color_id"),)
    id: int | None = Field(default=None, primary_key=True)
    kit_id: str = Field(foreign_key="kits.id", index=True)
    number: str
    color_id: int
    quantity: int
    part_json: str


class Batch(SQLModel, table=True):
    __tablename__ = "scan_batches"
    id: str = Field(primary_key=True)
    kit_id: str = Field(foreign_key="kits.id", index=True)
    capture_json: str
    review_json: str | None = None
    accepted: int | None = None
    created_at: str = Field(default_factory=timestamp)
    confirmed_at: str | None = None


class Item(SQLModel, table=True):
    __tablename__ = "inventory_items"
    __table_args__ = (UniqueConstraint("kit_id", "number", "color_id"),)
    id: int | None = Field(default=None, primary_key=True)
    kit_id: str = Field(foreign_key="kits.id", index=True)
    number: str
    color_id: int
    quantity: int
    part_json: str


class Evidence(SQLModel, table=True):
    __tablename__ = "item_evidence_crops"
    __table_args__ = (UniqueConstraint("batch_id", "detection_id"),)
    id: int | None = Field(default=None, primary_key=True)
    batch_id: str = Field(foreign_key="scan_batches.id", index=True)
    item_id: int = Field(foreign_key="inventory_items.id", index=True)
    detection_id: str
    path: str


def make_engine(settings: Settings) -> Engine:
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    url = settings.database_url or f"sqlite:///{settings.storage_dir / 'inventory.db'}"
    if not url.startswith("sqlite:///") or url == "sqlite:///:memory:":
        raise ValueError("Se requiere una base SQLite persistente")
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

    @event.listens_for(engine, "connect")
    def configure(connection: object, _record: object) -> None:
        import sqlite3

        assert isinstance(connection, sqlite3.Connection)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL").close()

    return engine
