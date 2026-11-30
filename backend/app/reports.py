import csv
import io
import json
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import TypedDict
from xml.etree import ElementTree

import typst

from .db import Kit
from .inventory import completeness
from .schemas import Count
from .vision import marker_png

TEMPLATES = Path(__file__).resolve().parent


class ReportRow(TypedDict):
    number: str
    name: str
    color_name: str
    expected: int | None
    counted: int
    missing: int
    thumbnail: str | None
    crops: list[str | None]


def missing_csv(rows: list[Count]) -> str:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["Part", "Color", "Quantity", "Is Spare"])
    for row in rows:
        if row.missing:
            writer.writerow([row.part.number, row.part.color_id, row.missing, "False"])
    return stream.getvalue()


def missing_xml(rows: list[Count]) -> bytes:
    needed: dict[tuple[str, int], int] = defaultdict(int)
    for row in rows:
        if row.missing and row.part.bl_number and row.part.bl_color is not None:
            needed[row.part.bl_number, row.part.bl_color] += row.missing
    root = ElementTree.Element("INVENTORY")
    for (number, color), quantity in sorted(needed.items()):
        entry = ElementTree.SubElement(root, "ITEM")
        for tag, value in (
            ("ITEMTYPE", "P"),
            ("ITEMID", number),
            ("COLOR", str(color)),
            ("MINQTY", str(quantity)),
        ):
            ElementTree.SubElement(entry, tag).text = value
    ElementTree.indent(root)
    stream = io.BytesIO()
    ElementTree.ElementTree(root).write(stream, encoding="utf-8", xml_declaration=True)
    return stream.getvalue()


def safe_asset(directory: Path, relative: str | None) -> str | None:
    if relative is None:
        return None
    path = directory / relative
    if path.resolve().is_relative_to(directory.resolve()) and path.is_file():
        return relative
    return None


def catalog_pdf(kit: Kit, rows: list[Count], storage: Path) -> bytes:
    groups: dict[str, list[ReportRow]] = defaultdict(list)
    missing = []
    for row in rows:
        part = row.part
        entry: ReportRow = {
            "number": part.number,
            "name": part.name,
            "color_name": part.color_name,
            "expected": row.expected,
            "counted": row.counted,
            "missing": row.missing,
            "thumbnail": safe_asset(storage, part.thumbnail),
            "crops": [safe_asset(storage, path) for path in row.crops],
        }
        groups[part.family].append(entry)
        if row.missing:
            missing.append(entry)
    electronics = []
    for family in ("Hubs", "Motores", "Sensores"):
        selected = [row for row in rows if row.part.family == family]
        electronics.append(
            {
                "family": family,
                "counted": sum(row.counted for row in selected),
                "expected": sum(row.expected or 0 for row in selected) if kit.set_code else None,
                "missing": sum(row.missing for row in selected),
            }
        )
    covered = completeness(rows)
    data = {
        "name": kit.name,
        "set_code": kit.set_code,
        "set_name": kit.set_name,
        "completeness": round(covered, 1) if covered is not None else None,
        "total": sum(row.counted for row in rows),
        "electronics": electronics,
        "missing": missing,
        "groups": [{"family": family, "rows": entries} for family, entries in groups.items()],
    }
    storage.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="report-", dir=storage) as work:
        directory = Path(work)
        # Typst receives a private export tree containing only this report's assets.
        for entries in groups.values():
            for entry in entries:
                for relative in [entry["thumbnail"], *entry["crops"]]:
                    if relative is None:
                        continue
                    destination = directory / relative
                    if not destination.exists():
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            destination.hardlink_to(storage / relative)
                        except OSError:
                            shutil.copyfile(storage / relative, destination)
        (directory / "catalog.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )
        source = directory / "catalog.typ"
        shutil.copyfile(TEMPLATES / "catalog.typ", source)
        return compile_pdf(source)


def markers_pdf() -> bytes:
    with tempfile.TemporaryDirectory(prefix="via4lego-markers-") as work:
        directory = Path(work)
        for marker_id in range(4):
            (directory / f"marker-{marker_id}.png").write_bytes(marker_png(marker_id))
        source = directory / "markers.typ"
        shutil.copyfile(TEMPLATES / "markers.typ", source)
        return compile_pdf(source)


def compile_pdf(source: Path) -> bytes:
    output = typst.compile(str(source), root=str(source.parent))
    if not isinstance(output, bytes):
        raise RuntimeError("Typst no devolvió un documento PDF")
    return output
