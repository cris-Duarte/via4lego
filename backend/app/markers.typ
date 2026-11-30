#set page(paper: "a4", margin: 18mm)
#set text(size: 11pt, lang: "es")
= Marcadores del tapete via4lego
Imprimí al 100 % en tamaño real. Cada cuadrado negro debe medir 24 mm de lado.
Conservá el margen blanco al recortar y colocá todos los marcadores con la parte
superior hacia el mismo lado.

#grid(
  columns: (1fr, 1fr), row-gutter: 14mm,
  ..(("0", "Superior izquierdo"), ("1", "Superior derecho"),
     ("3", "Inferior izquierdo"), ("2", "Inferior derecho")).map(((id, label)) =>
    align(center, block[
      #block(inset: 6mm, stroke: 0.4pt + luma(140))[
        #image("marker-" + id + ".png", width: 24mm, height: 24mm)
      ]
      #strong(id) · #label
    ])
  )
)

== Colocación
La esquina superior izquierda del cuadrado negro del marcador 0 es el origen.
Desde allí, las esquinas equivalentes de los marcadores 1, 2 y 3 quedan a
(376, 0), (376, 276) y (0, 276) mm, respectivamente. El borde exterior del conjunto
mide 400 × 300 mm.

Usá un tapete menta mate. Colocá las piezas dentro del rectángulo central de
340 × 240 mm, con un margen de 30 mm desde los bordes exteriores del conjunto.
Mantené los cuatro marcadores completamente visibles.
