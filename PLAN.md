# Documento de Arquitectura y Planeación: Inventario Visual para Kits de Robótica LEGO
**Proyecto:** LEGO Robotics Vision Inventory  
**Hardware Objetivo:** MacBook Pro M3 Pro · 18 GB RAM Unificada  
**Modo de Ejecución:** Nativo Determinista ARM64 · Aceleración GPU Apple MPS  
**Kits Objetivo:** LEGO Education SPIKE Prime & Mindstorms EV3 / NXT  

---

## 1. Resumen y Alcance del Problema
El sistema resuelve la auditoría e inventario ágil de múltiples cajas de robótica educativa (**LEGO Education SPIKE Prime** y **LEGO Mindstorms EV3 / NXT**), caracterizadas por cientos de piezas Technic pequeñas (pines, ejes de longitudes similares, vigas perforadas, engranajes) y componentes electrónicos de alto valor (Hubs programables, servomotores y sensores).

### Modalidad Dual de Inventario
- **Modo Guiado por Set Oficial (Opcional):** El usuario ingresa el código oficial del set (ej. `45678-1` para SPIKE Prime Core Set o `45544-1` para EV3 Core Set). El sistema descarga la plantilla ideal desde Rebrickable para calcular porcentajes de completitud, detectar piezas faltantes y acotar las predicciones visuales.
- **Modo "Caja Libre" (Sin Código de Set):** Para contenedores con repuestos mixtos o expansiones sin catalogar. Contabiliza y clasifica cada pieza y color desde cero sin restringirse a una plantilla previa.

### Dinámica Operativa y Entregable Obligatorio
- **Escaneo por Lotes sobre Tapete:** El usuario esparce un puñado de piezas separadas sobre un tapete contrastante enfocado cenitalmente con su **iPhone**, recibe feedback en tiempo real, captura el lote y valida las etiquetas en Realidad Aumentada (AR) antes de consolidar en base de datos.
- **Documento de Respaldo Visual:** Generación obligatoria de un **Catálogo PDF pieza por pieza**, mostrando el render oficial junto al mosaico de recortes fotográficos reales capturados de cada componente contado.

---

## 2. Decisión Arquitectónica: Por qué Nativo Determinista vs. Docker
En macOS sobre Apple Silicon, Docker Desktop opera dentro de una máquina virtual Linux ligera que introduce tres cuellos de botella críticos para visión artificial interactiva:
1. **Ahorro de Memoria Unificada (3–4 GB RAM):** Eliminar la VM de Linux preserva íntegros los 18 GB de RAM del M3 Pro para los tensores del modelo, el navegador y el procesamiento de imágenes en alta resolución.
2. **Acceso Directo a GPU Metal / MPS:** Los contenedores Linux en Mac no tienen passthrough a la GPU de Apple (`device="mps"`). Ejecutar nativamente en `arm64` eleva la detección en vivo de ~12 FPS (CPU virtualizada) a **>35–45 FPS sostenidos**.
3. **Soporte Nativo para Continuity Camera:** macOS expone el iPhone inalámbricamente como cámara de ultra-alta definición directamente al navegador y al sistema anfitrión, algo inaccesible como `/dev/video0` dentro de Docker sin puentes RTSP externos.

### Reemplazo de Reproducibilidad: Cadena de Bloqueo con Hashes SHA-256
Para garantizar el mismo determinismo que un `Dockerfile`, toda la cadena de herramientas queda estrictamente anclada mediante `mise.toml`, `uv.lock`, `pnpm-lock.yaml` y `SQLite 3 (Modo WAL)`.

---

## 3. Stack Tecnológico y Versiones Exactas Fijadas

### Gestores y Runtimes (`mise 2026.2.x`)
| Componente | Versión Fijada | Rol en la Arquitectura |
| :--- | :--- | :--- |
| Python (`arm64`) | `3.12.9` | Runtime óptimo con wheels nativos para PyTorch MPS y OpenCV |
| Node.js | `22.14.0 LTS` | Entorno de compilación y servidor Frontend local |
| `pnpm` | `10.5.0` | Gestor determinista de paquetes web |
| `uv` | `0.6.4` | Gestor de entornos y bloqueo criptográfico Python |

### Backend Python (`pyproject.toml` + `uv.lock`)
| Paquete | Versión Exacta | Función Específica |
| :--- | :--- | :--- |
| `torch` / `torchvision` | `== 2.14.1` / `== 0.29.1` | Inferencia acelerada en GPU del M3 Pro (`device="mps"`) |
| `ultralytics` | `== 8.4.175` | Modelo local YOLO26 (`yolo26s.pt`) para aislamiento en tiempo real |
| `opencv-python-headless` | `== 4.11.0.86` | Marcadores ArUco, rectificación de perspectiva y espacio de color `CIELAB` |
| `pillow` | `== 11.1.0` | Conversión de perfil Apple `Display-P3` a `JPEG sRGB` estándar |
| `fastapi` + `uvicorn[standard]` | `== 0.115.11` / `== 0.34.0` | API local asíncrona y streaming de metadatos por WebSocket |
| `httpx` | `== 0.28.1` | Consultas asíncronas concurrentes a Brickognize y Rebrickable |
| `sqlmodel` + `alembic` | `== 0.0.24` / `== 1.15.1` | ORM tipado y migraciones sobre SQLite 3 (WAL) |
| `typst` | `== 0.12.3` | Motor nativo en Rust para compilación ultrarrápida del catálogo PDF |

### Frontend Web Local & Herramientas QA
| Paquete | Versión Exacta | Función Específica |
| :--- | :--- | :--- |
| `vite` / `typescript` | `6.2.0` / `5.8.2` | Bundler instantáneo y seguridad de tipos |
| `react` + `react-dom` | `19.0.0` | Interfaz reactiva de escaneo, inventario y auditoría |
| `tailwindcss` / `zustand` | `4.0.9` / `5.0.3` | Estilizado limpio y estado en memoria de baja latencia para `<canvas>` AR |
| `@tanstack/react-query` | `5.67.1` | Sincronización de estado de lotes, sets y reportes |
| `ruff` / `mypy` / `pytest` | `0.9.9` / `1.15.0` / `8.3.5` | Linter, tipado estático estricto y regresión visual en Python |
| `eslint` / `vitest` / `playwright` | `9.21.0` / `3.0.7` / `1.51.0` | Calidad estática, pruebas unitarias y E2E en Frontend |

---

## 4. Archivos de Configuración Base Sugeridos

### 4.1 `./mise.toml`
```toml
# ./mise.toml
min_version = "2026.2.0"

[tools]
python = "3.12.9"
node = "22.14.0"
pnpm = "10.5.0"
uv = "0.6.4"

[env]
# Fuerza fallback limpio a CPU solo si algún operador puntual aún no existe en Metal
PYTORCH_ENABLE_MPS_FALLBACK = "1"
STORAGE_DIR = "{{config_root}}/storage"
DATABASE_URL = "sqlite:///{{config_root}}/storage/inventory.db"
VITE_API_BASE_URL = "http://127.0.0.1:8000"
VITE_WS_URL = "ws://127.0.0.1:8000/ws/stream"

[tasks.setup]
description = "Instala dependencias bloqueadas por hash en Backend y Frontend"
run = [
  "mkdir -p storage/crops storage/batches storage/official_thumbs",
  "cd backend && uv sync --frozen",
  "cd frontend && pnpm install --frozen-lockfile"
]

[tasks.dev-backend]
description = "Inicia FastAPI + Motor YOLO26 sobre GPU Apple MPS"
dir = "backend"
run = "uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

[tasks.dev-frontend]
description = "Inicia interfaz React 19 + Overlay AR en localhost:5173"
dir = "frontend"
run = "pnpm dev --port 5173 --strictPort"

[tasks.qa]
description = "Compuerta completa de Revisión de Código y Control de Calidad"
run = [
  "cd backend && uv run ruff check . && uv run ruff format --check .",
  "cd backend && uv run mypy app",
  "cd backend && uv run pytest -v --tb=short",
  "cd frontend && pnpm run lint && pnpm run typecheck && pnpm run test:run"
]
```

### 4.2 `./backend/pyproject.toml`
```toml
# ./backend/pyproject.toml
[project]
name = "lego-robotics-vision-backend"
version = "0.1.0"
description = "Motor local de visión MPS, inventario SQLite WAL y catálogo PDF Typst"
requires-python = "==3.12.9"
dependencies = [
  "torch==2.14.1",
  "torchvision==0.29.1",
  "ultralytics==8.4.175",
  "opencv-python-headless==4.11.0.86",
  "pillow==11.1.0",
  "numpy==2.1.3",
  "fastapi==0.115.11",
  "uvicorn[standard]==0.34.0",
  "websockets==15.0",
  "python-multipart==0.0.20",
  "httpx==0.28.1",
  "sqlmodel==0.0.24",
  "alembic==1.15.1",
  "pydantic-settings==2.8.1",
  "typst==0.12.3",
]

[dependency-groups]
dev = [
  "ruff==0.9.9",
  "mypy==1.15.0",
  "pytest==8.3.5",
  "pytest-asyncio==0.25.3",
  "pytest-cov==6.0.0",
]

[tool.uv]
# Garantiza resolución exclusiva para Apple Silicon (M3 Pro arm64)
environments = ["sys_platform == 'darwin' and platform_machine == 'arm64'"]

[tool.ruff]
target-version = "py312"
line-length = 100

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "ASYNC", "SIM", "N", "RUF"]

[tool.mypy]
python_version = "3.12"
strict = true
plugins = ["pydantic.mypy"]
ignore_missing_imports = true

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
markers = [
  "golden_vision: pruebas de regresion visual con fotos reales de SPIKE Prime y EV3",
  "mps_perf: verificacion de latencia y memoria en GPU Apple Silicon",
]
```

### 4.3 `./frontend/package.json`
```json
{
  "name": "lego-robotics-vision-ui",
  "version": "0.1.0",
  "private": true,
  "type": "module",
  "packageManager": "pnpm@10.5.0",
  "engines": {
    "node": "22.14.0",
    "pnpm": "10.5.0"
  },
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "preview": "vite preview",
    "typecheck": "tsc --noEmit",
    "lint": "eslint . --max-warnings 0",
    "test:run": "vitest run",
    "test:e2e": "playwright test"
  },
  "dependencies": {
    "@tanstack/react-query": "5.67.1",
    "lucide-react": "0.477.0",
    "react": "19.0.0",
    "react-dom": "19.0.0",
    "tailwindcss": "4.0.9",
    "zustand": "5.0.3"
  },
  "devDependencies": {
    "@eslint/js": "9.21.0",
    "@playwright/test": "1.51.0",
    "@tailwindcss/vite": "4.0.9",
    "@types/react": "19.0.10",
    "@types/react-dom": "19.0.4",
    "@vitejs/plugin-react": "4.3.4",
    "eslint": "9.21.0",
    "eslint-plugin-react-hooks": "5.2.0",
    "typescript": "5.8.2",
    "typescript-eslint": "8.25.0",
    "vite": "6.2.0",
    "vitest": "3.0.7"
  }
}
```

---

## 5. Pipeline Físico y de Visión Artificial (iPhone + ArUco + IA Híbrida)
- **Tapete Verde Menta (~99% contraste):** Separa limpiamente piezas blancas, grises (`Light Bluish Gray`), negras y colores SPIKE Prime.
- **Escala Exacta (`1 stud LEGO = 8.0 mm`):** Cuatro marcadores **ArUco** permiten a OpenCV corregir perspectiva y distinguir un **eje Technic 5L (40.0 mm)** de uno **6L (48.0 mm)**.
- **Reconocimiento en Dos Etapas:**
  1. *Etapa 1 — Previsualización en Vivo (>35 FPS locales en M3 Pro):* `Continuity Camera` -> `WebRTC` -> `FastAPI WS` -> `YOLO26 MPS` (cajas verdes = aisladas, naranjas = colisión).
  2. *Etapa 2 — Identificación Híbrida del Lote:* Fotograma `2048 px` convertido a `JPEG sRGB`, consulta concurrente a `Brickognize API` ponderada con caché de `Rebrickable API v3`, medición milimétrica ArUco y delta de color `CIELAB`.

---

## 6. Flujo UX y Feedback de Realidad Aumentada (AR)
Tras capturar una tanda, el video pasa a **Revisión AR Interactiva**:
- **Preaprobación automática (>85%):** Etiquetas en esmeralda listas para persistir.
- **Resolución rápida (<85%):** Etiquetas en **ámbar** con selector rápido de los **3 mejores candidatos** o búsqueda manual antes de escribir en SQLite.

---

## 7. Modelo de Datos y Almacenamiento Local
Directorio autocontenido: `./storage/inventory.db`, `./storage/crops/`, `./storage/batches/` y `./storage/official_thumbs/`.
- `kits`, `kit_expected_parts`, `scan_batches`, `inventory_items` e `item_evidence_crops`.

---

## 8. Especificación del Catálogo PDF Pieza por Pieza (Typst)
1. **Cabecera Ejecutiva:** Caja, código de set (si aplica), completitud global y estado de Hubs, motores y sensores.
2. **Catálogo Visual por Familia:** Render Oficial vs. Mosaico de recortes reales capturados en el tapete + estado de conteo.
3. **Anexo de Piezas Faltantes:** Exportable directamente a **CSV** y **BrickLink / Rebrickable XML**.

---

## 9. Revisión de Código y Control de Calidad (QA)
1. **Compuerta Estática Automatizada (`mise run qa`):** Ejecución sin advertencias de `ruff check`, `ruff format --check`, `mypy --strict`, `eslint --max-warnings 0` y `tsc --noEmit`.
2. **Golden Dataset de Regresión Visual:** 12 lotes reales fijos de SPIKE Prime y EV3 en `./backend/tests/golden_batches/` verificando precisión >95% y desambiguación exacta de ejes 5L vs 6L.
3. **Perfilado en M3 Pro (18 GB RAM):** Monitoreo de memoria unificada en PyTorch MPS (<3.5 GB tras 25 lotes continuos), >=35 FPS en streaming local y generación PDF <1.0 s.
4. **Protocolo de Code Review:** Verificación de conversión `Display-P3 -> sRGB`, transacciones atómicas en SQLite WAL al aprobar lotes y tolerancia a fallos/rate-limits de APIs externas.

---

## 10. Hoja de Ruta de Implementación (18 Días / 5 Fases)
- **Fase 1 (Días 1–3):** Configuración `mise.toml`, `pyproject.toml`, `package.json`, base SQLite WAL y sincronización Rebrickable.
- **Fase 2 (Días 4–7):** Integración WebRTC con Continuity Camera, calibración de tapete ArUco y streaming YOLO26 en GPU MPS.
- **Fase 3 (Días 8–12):** Captura de lotes 2048 px, consultas paralelas a Brickognize, validación mm/CIELAB e interfaz de Revisión AR.
- **Fase 4 (Días 13–15):** Compilador de Catálogo PDF pieza por pieza en Typst y exportación CSV/XML de faltantes.
- **Fase 5 (Días 16–18):** Revisión integral de código, pruebas de regresión con Golden Dataset físico, auditoría de memoria MPS y suite E2E en Playwright.
