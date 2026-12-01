# via4lego

Inventario visual local para cajas de robótica LEGO Education SPIKE Prime,
Mindstorms EV3 y NXT. Cada pieza confirmada queda asociada con un recorte del
lote. El inventario se puede consultar en pantalla y descargar como catálogo PDF.

## Instalación en macOS ARM64

Usá macOS 14 o posterior y mise 2026.2.0 o posterior. Desde la raíz del repositorio:

```sh
cp .env.example .env
mise trust
mise install
mise run setup
```

El setup usa Python 3.12.9, uv 0.6.4, Node 22.14.0 y pnpm 10.5.0.
Instala desde los archivos de bloqueo y ejecuta las migraciones de SQLite.

En dos terminales, ejecutá:

```sh
mise run dev-backend
```

```sh
mise run dev-frontend
```

Abrí [via4lego en el navegador](http://127.0.0.1:5173). Ambos servicios escuchan
solo en loopback. Las fotos, los recortes, las miniaturas y la base
SQLite se guardan en `storage/`. Para respaldar el inventario, detené el backend
y copiá ese directorio completo.

## Inventariar una caja

1. En **Nueva caja**, elegí **Caja libre** para repuestos, o **Set oficial** para
   sincronizar una lista esperada. Por ejemplo, `45678-1` para SPIKE Prime o
   `45544-1` para EV3. Para sincronizar un set nuevo, agregá
   `REBRICKABLE_API_KEY` a `.env` y reiniciá el backend.
2. Descargá **Marcadores ArUco** desde la app. Imprimí a tamaño real y comprobá
   los 24 mm de cada cuadrado. Colocalos en un tapete menta mate con el esquema
   de 400 × 300 mm del PDF. Distribuí las piezas dentro del rectángulo central,
   con espacio alrededor y luz uniforme.
3. En el Mac, activá **Continuity Camera** en el iPhone y montalo apuntando hacia
   abajo. En la app, elegí **Activar cámara**, otorgá el permiso del navegador y
   seleccioná el iPhone en el selector si hay varias cámaras. También podés
   cargar una foto JPEG, PNG o WebP. [Requisitos de Continuity Camera](https://support.apple.com/en-us/102546)
4. Revisá las sugerencias preseleccionadas y sumalas juntas con **Confirmar lote**.
   Si hay dudas, **Sumar piezas listas** guarda las evidencias de las ya
   identificadas y deja las demás pendientes en el historial. Para resolver una
   pendiente, elegí un candidato o buscá por código o nombre. También podés
   ingresar la identificación a mano, ajustar, añadir o descartar recortes.
5. En **Inventario**, descargá el **Catálogo PDF**. En el modo guiado también
   podés exportar los faltantes como CSV de Rebrickable y XML de BrickLink.
   La pantalla lista las referencias cuya equivalencia BrickLink es ambigua o
   está ausente. El CSV incluye todos los faltantes.

Con `BRICKOGNIZE_ENABLED=true`, al capturar se envían los recortes aislados a
Brickognize para sugerir identificaciones. Usá `false` para trabajar con
detección OpenCV y revisión manual. Las plantillas y miniaturas ya descargadas
se pueden reutilizar localmente.

## Conteo en vivo

Abrí **Conteo en vivo**, activá la cámara y tocá una pieza en el video. El
número grande se actualiza a medida que agregás o retirás piezas que coinciden
con esa referencia. Las diferencias de forma, tamaño o color se señalan sobre
el video. Separá las piezas marcadas para revisar e iluminá el tapete de manera
uniforme.

Colocá las piezas con la misma cara hacia arriba. Podés girarlas sobre el
tapete y retirar la pieza que elegiste como referencia. Si movés la cámara o
cambiás el encuadre, usá **Cambiar referencia**. Los marcadores ArUco ayudan a
compensar la perspectiva. El conteo es temporal y funciona localmente.

## YOLO26 y MPS

La instalación base usa OpenCV y ArUco. Para activar el detector opcional,
proporcioná pesos de detección YOLO26 entrenados para LEGO, en un archivo
`.pt` de confianza. Indicá la ruta absoluta en `YOLO_WEIGHTS` y el SHA-256
en `YOLO_SHA256`, e instalá el extra:

```sh
cd backend
mise exec -- uv sync --frozen --extra yolo
```

Reiniciá el backend. La vista en vivo indica **YOLO26 · MPS** cuando el modelo
está aportando detecciones. Si el dispositivo o los pesos no están disponibles,
la app sigue con OpenCV. El código de via4lego se mantiene en MIT para el flujo
base. Revisá las condiciones AGPL-3.0 o Enterprise de Ultralytics antes de
distribuir una integración con YOLO o sus pesos. [Licencias de Ultralytics](https://www.ultralytics.com/license)

## Pruebas

```sh
mise run qa
mise exec -- sh -c 'cd frontend && pnpm exec playwright install chromium'
mise run e2e
```

Podés usar Chrome instalado con `VIA4LEGO_CHROME=1 mise run e2e`. Playwright
arranca sus propios servidores en los puertos 48101 y 4173 y usa una base
temporal con catálogos simulados. Los lotes físicos y pesos LEGO se agregan
localmente para verificar la precisión, memoria MPS, FPS y latencia del PDF en el M3 Pro. El [protocolo de
regresión](backend/tests/golden_batches/README.md) describe el formato y la medición.
