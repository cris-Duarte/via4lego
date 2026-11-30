import asyncio
import hashlib
import logging
import math
import re
from functools import lru_cache
from typing import Any, TypeVar
from urllib.parse import urlsplit

import cv2
import httpx
import numpy as np
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .config import Settings
from .schemas import Candidate, Expected, Part, Template
from .vision import InvalidPhotoError, decode_photo, jpeg, write_atomic

REBRICKABLE = "https://rebrickable.com/api/v3/"
BRICKOGNIZE = "https://api.brickognize.com/predict/parts/"
log = logging.getLogger(__name__)
Model = TypeVar("Model", bound=BaseModel)


class CatalogError(Exception):
    def __init__(self, message: str, status: int = 503) -> None:
        super().__init__(message)
        self.status = status


class Color(BaseModel):
    id: int
    name: str
    rgb: str = Field(pattern=r"^[0-9a-fA-F]{6}$")
    bl_id: int | None = None


# Common opaque Technic and SPIKE colors. The full palette is cached when authenticated.
COMMON_COLORS = [
    Color(id=color_id, name=name, rgb=rgb)
    for color_id, name, rgb in [
        (0, "Black", "05131D"),
        (1, "Blue", "0055BF"),
        (2, "Green", "237841"),
        (3, "Dark Turquoise", "008F9B"),
        (4, "Red", "C91A09"),
        (14, "Yellow", "F2CD37"),
        (15, "White", "FFFFFF"),
        (19, "Tan", "E4CD9E"),
        (25, "Orange", "FE8A18"),
        (26, "Magenta", "923978"),
        (27, "Lime", "BBE90B"),
        (28, "Dark Tan", "958A73"),
        (29, "Bright Pink", "E4ADC8"),
        (70, "Reddish Brown", "582A12"),
        (71, "Light Bluish Gray", "A0A5A9"),
        (72, "Dark Bluish Gray", "6C6E68"),
        (73, "Medium Blue", "5A93DB"),
        (85, "Dark Purple", "3F3691"),
        (191, "Bright Light Orange", "F8BB3D"),
        (226, "Bright Light Yellow", "FFF03A"),
        (272, "Dark Blue", "0A3463"),
        (321, "Dark Azure", "078BC9"),
        (322, "Medium Azure", "36AEBF"),
        (323, "Light Aqua", "ADC3C0"),
        (462, "Medium Orange", "FFA70B"),
    ]
]


class ColorCache(BaseModel):
    colors: list[Color]


class FamilyCache(BaseModel):
    families: dict[int, str]


class BrickHit(BaseModel):
    id: str
    name: str
    score: float
    img_url: str | None = None
    category: str | None = None
    external_sites: list[dict[str, str]] = []
    type: str = "part"


class BrickResult(BaseModel):
    items: list[BrickHit]


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def family_for(name: str, category: str | None = None) -> str:
    label = f"{name} {category or ''}".casefold()
    if re.search(r"\bsensor", label):
        return "Sensores"
    if re.search(r"\b(?:servo|motor)", label):
        return "Motores"
    if re.search(r"\b(?:hub|intelligent brick|programmable brick)\b", label):
        return "Hubs"
    if category:
        return {
            "technic axles": "Ejes",
            "technic pins": "Pines",
            "technic beams": "Vigas",
            "technic gears": "Engranajes",
        }.get(category.casefold(), category)
    if re.search(r"\b(?:eje|axle)\b", label):
        return "Ejes"
    return "Otras piezas"


def _single_id(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("ext_ids")
    if not isinstance(value, list):
        return None
    ids = {str(item) for item in value if isinstance(item, str | int) and str(item)}
    return next(iter(ids)) if len(ids) == 1 else None


def bricklink_color(raw: dict[str, Any]) -> int | None:
    value = _single_id((raw.get("external_ids") or {}).get("BrickLink"))
    return int(value) if value is not None and value.isdecimal() else None


def measured_match(number: str, name: str, length: float | None) -> float | None:
    if length is None:
        return None
    studs = {"32073": 5, "3706": 6}.get(number)
    if studs is None and (match := re.search(r"\bAxle\s+(\d{1,2})L\b", name, re.I)):
        studs = int(match[1])
    if studs is None:
        return None
    difference = abs(length - studs * 8.0)
    return max(0.0, 1.0 - difference / 8.0)


@lru_cache(maxsize=512)
def lab_for_rgb(rgb: str) -> tuple[float, float, float]:
    pixels = np.array([[[int(rgb[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]]], dtype=np.float32)
    light, a, b = cv2.cvtColor(pixels, cv2.COLOR_RGB2LAB)[0, 0]
    return float(light), float(a), float(b)


def delta(rgb: str | None, lab: tuple[float, float, float] | None) -> float:
    if not rgb or lab is None:
        return float("inf")
    return math.dist(lab_for_rgb(rgb), lab)


def thumbnail_key(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parsed = urlsplit(url)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or port
        or host not in {"cdn.rebrickable.com", "media.rebrickable.com", "storage.googleapis.com"}
        or (
            host == "storage.googleapis.com"
            and not parsed.path.startswith("/brickognize-static/thumbnails/")
        )
    ):
        return None
    return f"official_thumbs/{hashlib.sha256(url.encode()).hexdigest()}.jpg"


class Catalog:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.client = client
        self.catalog_slots = asyncio.Lock()
        self.next_catalog_request = 0.0
        self.brick_slots = asyncio.Semaphore(4)
        self.brick_wait_until = 0.0
        self.thumbnail_slots = asyncio.Semaphore(8)
        self.color_cache: list[Color] | None = None

    def _cache(self, key: str, model: type[Model]) -> Model | None:
        try:
            return model.model_validate_json((self.settings.storage_dir / key).read_bytes())
        except (OSError, ValidationError):
            return None

    async def _store(self, key: str, value: BaseModel) -> None:
        await run_in_threadpool(
            write_atomic, self.settings.storage_dir / key, value.model_dump_json().encode()
        )

    @staticmethod
    def configured(settings: Settings) -> bool:
        return bool(
            settings.rebrickable_api_key and settings.rebrickable_api_key.get_secret_value().strip()
        )

    async def _rb(self, path: str, params: dict[str, str | int] | None = None) -> dict[str, Any]:
        if not self.configured(self.settings):
            raise CatalogError("Configurá REBRICKABLE_API_KEY para consultar el catálogo")
        url = path if path.startswith("https://") else REBRICKABLE + path
        if not url.startswith(REBRICKABLE):
            raise CatalogError("La paginación de Rebrickable devolvió una URL inesperada")
        assert self.settings.rebrickable_api_key is not None
        headers = {
            "Authorization": f"key {self.settings.rebrickable_api_key.get_secret_value().strip()}"
        }
        async with self.catalog_slots:
            loop = asyncio.get_running_loop()
            for attempt in range(2):
                delay = self.next_catalog_request - loop.time()
                if delay > 4:
                    raise CatalogError(
                        "Rebrickable limitó las consultas. Volvé a intentar más tarde."
                    )
                if delay > 0:
                    await asyncio.sleep(delay)
                self.next_catalog_request = loop.time() + 1
                try:
                    result = await self.client.get(url, params=params, headers=headers)
                except httpx.HTTPError as exc:
                    if attempt == 0:
                        continue
                    raise CatalogError(
                        "Rebrickable no responde. Volvé a intentar más tarde."
                    ) from exc
                if result.status_code == 429:
                    self.next_catalog_request = loop.time() + retry_delay(result)
                    if attempt == 0:
                        continue
                    raise CatalogError(
                        "Rebrickable limitó las consultas. Volvé a intentar más tarde."
                    )
                if result.status_code in (401, 403):
                    raise CatalogError("Rebrickable rechazó la credencial configurada")
                if result.status_code == 404:
                    raise CatalogError("Rebrickable no encuentra la referencia solicitada", 404)
                if result.status_code >= 500 and attempt == 0:
                    continue
                try:
                    result.raise_for_status()
                    data = result.json()
                    if not isinstance(data, dict):
                        raise ValueError("Se esperaba un objeto")
                    return data
                except (httpx.HTTPError, ValueError) as exc:
                    raise CatalogError("Rebrickable devolvió una respuesta inválida") from exc
        raise CatalogError("Rebrickable no responde")

    async def _pages(
        self, path: str, params: dict[str, str | int] | None = None
    ) -> list[dict[str, Any]]:
        url: str | None = path
        query = {"page_size": 1000, **(params or {})}
        visited: set[str] = set()
        rows: list[dict[str, Any]] = []
        while url:
            if url in visited or len(visited) >= 100:
                raise CatalogError("La paginación de Rebrickable está incompleta")
            visited.add(url)
            page = await self._rb(url, query if url == path else None)
            if not isinstance(page.get("results"), list):
                raise CatalogError("Rebrickable devolvió una página inválida")
            rows.extend(page["results"])
            url = page.get("next")
        return rows

    async def colors(self) -> list[Color]:
        if self.color_cache is not None:
            return self.color_cache
        key = "catalog/colors.json"
        if cached := self._cache(key, ColorCache):
            self.color_cache = cached.colors
            return cached.colors
        if self.configured(self.settings):
            try:
                rows = await self._pages("lego/colors/")
                colors = [
                    Color(
                        id=row["id"], name=row["name"], rgb=row["rgb"], bl_id=bricklink_color(row)
                    )
                    for row in rows
                    if str(row.get("rgb", "")).strip()
                ]
                if colors:
                    await self._store(key, ColorCache(colors=colors))
                    self.color_cache = colors
                    return colors
            except (CatalogError, ValueError, KeyError, TypeError, AttributeError) as exc:
                log.info("Paleta remota no disponible: %s", exc)
        return COMMON_COLORS

    async def _families(self) -> dict[int, str]:
        key = "catalog/families.json"
        if cached := self._cache(key, FamilyCache):
            return cached.families
        try:
            rows = await self._pages("lego/part_categories/")
            families = {int(row["id"]): str(row["name"]) for row in rows}
            await self._store(key, FamilyCache(families=families))
            return families
        except (CatalogError, ValueError, KeyError, TypeError):
            return {}

    async def template(self, code: str) -> Template:
        key = f"catalog/{code}.json"
        if cached := self._cache(key, Template):
            return cached
        details = await self._rb(f"lego/sets/{code}/")
        rows = await self._pages(f"lego/sets/{code}/parts/", {"inc_part_details": 1})
        palette = {color.id: color for color in await self.colors()}
        families = await self._families()
        grouped: dict[tuple[str, int], Expected] = {}
        try:
            for row in rows:
                if row.get("is_spare"):
                    continue
                color = row["color"]
                raw = row["part"]
                color_id = int(color["id"])
                known = palette.get(color_id)
                number, name = raw["part_num"], raw["name"]
                url = raw.get("part_img_url")
                external = (raw.get("external_ids") or {}).get("BrickLink")
                part = Part(
                    number=number,
                    name=name,
                    color_id=color_id,
                    color_name=color["name"],
                    family=family_for(name, families.get(raw.get("part_cat_id"))),
                    rgb=color.get("rgb") or (known.rgb if known else None),
                    image_url=url,
                    thumbnail=thumbnail_key(url),
                    bl_number=_single_id(external),
                    bl_color=bricklink_color(color)
                    if not known or known.bl_id is None
                    else known.bl_id,
                )
                pair = part.number, part.color_id
                entry = Expected(part=part, quantity=int(row["quantity"]))
                if pair in grouped:
                    grouped[pair].quantity += entry.quantity
                else:
                    grouped[pair] = entry
            result = Template(name=details["name"], parts=list(grouped.values()))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise CatalogError("No se pudo interpretar el inventario del set") from exc
        await self._store(key, result)
        return result

    async def search(self, query: str) -> list[Part]:
        if not self.configured(self.settings):
            return []
        page = await self._rb(
            "lego/parts/", {"search": query, "page_size": 15, "inc_part_details": 1}
        )
        rows = page.get("results", [])
        families = await self._families()
        result: list[Part] = []
        for row in rows:
            try:
                number, name = row["part_num"], row["name"]
                url = row.get("part_img_url")
                result.append(
                    Part(
                        number=number,
                        name=name,
                        color_id=-1,
                        color_name="Por elegir",
                        family=family_for(name, families.get(row.get("part_cat_id"))),
                        image_url=url,
                        thumbnail=thumbnail_key(url),
                        bl_number=_single_id((row.get("external_ids") or {}).get("BrickLink")),
                    )
                )
            except (ValueError, KeyError, TypeError):
                continue
        return result

    async def identify(self, data: bytes) -> list[BrickHit]:
        if not self.settings.brickognize_enabled:
            return []
        async with self.brick_slots:
            loop = asyncio.get_running_loop()
            if loop.time() < self.brick_wait_until:
                raise CatalogError("Brickognize limitó el reconocimiento")
            for attempt in range(2):
                try:
                    result = await self.client.post(
                        BRICKOGNIZE,
                        params={"top_k_items": 8},
                        files={"query_image": ("recorte.jpg", data, "image/jpeg")},
                    )
                    if result.status_code == 429:
                        self.brick_wait_until = loop.time() + retry_delay(result)
                        raise CatalogError("Brickognize limitó el reconocimiento")
                    if result.status_code >= 500 and attempt == 0:
                        await asyncio.sleep(0.25)
                        continue
                    result.raise_for_status()
                    return BrickResult.model_validate(result.json()).items
                except httpx.TransportError as exc:
                    if attempt == 0:
                        continue
                    raise CatalogError("Brickognize no responde") from exc
                except (httpx.HTTPError, ValueError) as exc:
                    raise CatalogError("Brickognize devolvió una respuesta inválida") from exc
        return []

    async def cache_thumb(self, part: Part) -> None:
        url = part.image_url
        if not url or not (key := thumbnail_key(url)):
            return
        path = self.settings.storage_dir / key
        async with self.thumbnail_slots:
            if path.is_file():
                return
            try:
                async with self.client.stream("GET", url, timeout=4.0) as response:
                    response.raise_for_status()
                    payload = bytearray()
                    async for chunk in response.aiter_bytes():
                        payload.extend(chunk)
                        if len(payload) > 2_000_000:
                            return
                image = await run_in_threadpool(decode_photo, bytes(payload), 240)
                await run_in_threadpool(write_atomic, path, jpeg(image, 86))
            except (httpx.HTTPError, InvalidPhotoError, OSError, ValueError):
                return

    async def cache_thumbnails(self, parts: list[Part]) -> None:
        unique = list({part.thumbnail: part for part in parts if part.thumbnail}.values())
        for offset in range(0, len(unique), 40):
            await asyncio.gather(*(self.cache_thumb(part) for part in unique[offset : offset + 40]))


def retry_delay(result: httpx.Response) -> float:
    try:
        raw: str | float = result.headers.get("Retry-After", "")
        if not raw:
            match = re.search(r"available in (\d+(?:\.\d+)?)", result.text)
            raw = match[1] if match else 2.0
        return min(3600.0, max(1.0, float(raw)))
    except ValueError:
        return 2.0


def brick_rebrickable_number(hit: BrickHit) -> str | None:
    for site in hit.external_sites:
        try:
            url = urlsplit(site.get("url", ""))
            if url.hostname in {"rebrickable.com", "www.rebrickable.com"}:
                match = re.match(r"/parts/([\w.-]+)/", url.path)
                if match:
                    return match[1]
        except ValueError:
            continue
    return None


def rank(
    hits: list[BrickHit],
    expected: list[Part],
    colors: list[Color],
    lab: tuple[float, float, float] | None,
    length_mm: float | None,
) -> list[Candidate]:
    ranked: dict[tuple[str, int], Candidate] = {}
    matching_colors = sorted(
        ((delta(color.rgb, lab), color) for color in colors if color.id >= 0 and color.rgb),
        key=lambda pair: pair[0],
    )[:2]
    for hit in hits:
        if hit.type != "part":
            continue
        canonical = brick_rebrickable_number(hit)
        options = [
            part
            for part in expected
            if (canonical == part.number if canonical else hit.id in (part.bl_number, part.number))
        ]
        candidates = [*options]
        number = canonical or (
            options[0].number if len({part.number for part in options}) == 1 else None
        )
        for distance, color in matching_colors:
            if distance > 32:
                continue
            if any(part.color_id == color.id for part in candidates):
                continue
            try:
                part_id = number if number else f"bl:{hit.id}"
                candidates.append(
                    Part(
                        number=part_id,
                        name=hit.name,
                        color_id=color.id,
                        color_name=color.name,
                        family=family_for(hit.name, hit.category),
                        rgb=color.rgb,
                        image_url=hit.img_url,
                        thumbnail=thumbnail_key(hit.img_url),
                        bl_number=hit.id,
                        bl_color=color.bl_id,
                    )
                )
            except ValueError:
                continue
        if not candidates:
            try:
                candidates.append(
                    Part(
                        number=number or f"bl:{hit.id}",
                        name=hit.name,
                        color_id=-1,
                        color_name="Por elegir",
                        family=family_for(hit.name, hit.category),
                        image_url=hit.img_url,
                        thumbnail=thumbnail_key(hit.img_url),
                        bl_number=hit.id,
                    )
                )
            except ValueError:
                continue
        for part in candidates:
            distance = delta(part.rgb, lab)
            color_fit = max(0.0, 1.0 - distance / 30)
            score = 0.78 * min(1.0, max(0.0, hit.score)) + 0.22 * color_fit
            if part in options:
                score = min(1.0, score + 0.03)
            if (axis_fit := measured_match(part.number, part.name, length_mm)) is not None:
                score = min(1.0, max(0.0, score + 0.14 * (2 * axis_fit - 1)))
                if axis_fit < 0.55:
                    score = min(score, 0.85)
            if part.color_id < 0 or (part.number.startswith("bl:") and expected) or distance > 22:
                score = min(score, 0.85)
            key = part.number, part.color_id
            if key not in ranked or score > ranked[key].score:
                ranked[key] = Candidate(part=part, score=score)
    return sorted(ranked.values(), key=lambda candidate: -candidate.score)[:3]
