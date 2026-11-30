# Lotes físicos de regresión

Reuní 12 fotos distintas con piezas reales de SPIKE Prime (45678-1) y EV3 (45544-1).
Incluí ejes 5L (32073), 6L (3706), distintos colores, pines, vigas, engranajes,
hubs, motores y sensores. Tomá fotos cenitales y también con perspectiva moderada.
Usá el tapete calibrado y reservá estas fotos para evaluación, fuera del entrenamiento
de los pesos. Guardá las fotos y el manifiesto localmente, o indicá su ruta con
`mise run benchmark -- --manifest /ruta/al/manifest.json`.

La lista `batches` debe contener 12 entradas con este formato. Las coordenadas son
fracciones de la imagen rectificada que muestra la revisión, con origen arriba a
la izquierda. Cada pieza física lleva su propia etiqueta, incluso las repetidas.

```json
{
  "batches": [
    {
      "image": "lote-01.jpg",
      "set_code": "45678-1",
      "pieces": [
        {
          "number": "32073",
          "name": "Technic Axle 5L",
          "color_id": 0,
          "color_name": "Black",
          "box": {"x": 0.20, "y": 0.25, "w": 0.18, "h": 0.03}
        }
      ]
    }
  ]
}
```

El script evalúa la primera sugerencia de pieza y color por recorte, emparejando
cajas con IoU ≥ 0,5. Las detecciones sobrantes y las piezas sin identificar cuentan
como errores. Para los ejes exige el código correcto y una medida dentro de ±2,5 mm.
Mide memoria del driver MPS tras 25 capturas, FPS del recorrido WebSocket ASGI con
un fotograma en vuelo y una descarga del PDF en caliente. El resultado usa una base
temporal. Probá también el iPhone y los FPS percibidos en el navegador del Mac objetivo.
