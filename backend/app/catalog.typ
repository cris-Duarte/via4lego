#let data = json("catalog.json")
#let ink = rgb("#182e29")
#let green = rgb("#176952")
#let muted = rgb("#526863")
#let pale = rgb("#e8f5ef")
#set page(paper: "a4", margin: (x: 17mm, top: 17mm, bottom: 17mm),
  footer: context [
    #line(length: 100%, stroke: rgb("#d8e8df"))
    #text(size: 8pt, fill: muted)[via4lego · Inventario visual #h(1fr) #counter(page).display()]
  ],
)
#set text(font: "Libertinus Serif", size: 10pt, fill: ink, lang: "es")
#set par(leading: 0.55em)
#set heading(numbering: none)
#show heading.where(level: 1): set text(size: 15pt, fill: green)
#show heading.where(level: 2): set text(size: 11pt, fill: green)
#let preview(path, width: 20mm, height: 14mm) = block(
  width: width, height: height, fill: pale, radius: 2pt, clip: true,
  align(center + horizon, if path == none {
    text(size: 6pt, fill: muted)[Sin imagen]
  } else { image(path, width: width, height: height, fit: "contain") }),
)
#let status(row) = if row.expected == none {
  [#row.counted contadas]
} else if row.missing > 0 {
  [#row.counted / #row.expected · Faltan #row.missing]
} else if row.counted > row.expected {
  [#row.counted / #row.expected · Excedentes]
} else {
  [#row.counted / #row.expected · Completo]
}
#let mosaic(paths) = grid(columns: (20mm,) * 6, gutter: 3pt, ..paths.map(path => preview(path)))

#block(width: 100%, fill: pale, radius: 7pt, inset: (x: 13pt, y: 12pt))[
  #text(size: 8pt, weight: "bold", fill: green)[VIA4LEGO · CATÁLOGO DE INVENTARIO] #linebreak()
  #text(size: 24pt, weight: "bold")[#data.name] #linebreak()
  #if data.set_code == none [Caja libre] else [Set #data.set_code · #data.set_name]
  #linebreak()
  #if data.completeness != none [#str(data.completeness).replace(".", ",") % de completitud · ]
  #if data.total == 1 [1 pieza confirmada] else [#data.total piezas confirmadas]
]

= Componentes electrónicos
#grid(columns: (1fr, 1fr, 1fr), gutter: 8pt, ..data.electronics.map(group =>
  block(width: 100%, inset: 7pt, stroke: rgb("#d8e8df"), radius: 4pt)[
    #strong(group.family)\
    #if group.expected == none or group.expected == 0 [#group.counted contados] else {
      status(group)
    }
  ]
))

= Catálogo visual
#text(fill: muted)[Miniatura de catálogo y recortes reales por referencia y color.]
#if data.groups.len() == 0 [Aún no hay piezas confirmadas.]
#for group in data.groups {
  heading(level: 2, group.family)
  for row in group.rows {
    block(breakable: false, inset: (bottom: 4pt), width: 100%)[
      #grid(columns: (25mm, 1fr), gutter: 8pt,
        preview(row.thumbnail, width: 25mm, height: 18mm),
        stack(spacing: 3pt,
          strong(row.name),
          text(fill: muted)[#row.number · #row.color_name · #status(row)],
          if row.crops.len() == 0 [Sin recortes confirmados.] else {
            mosaic(row.crops.slice(0, calc.min(6, row.crops.len())))
          },
        ),
      )
    ]
    for start in range(calc.min(6, row.crops.len()), row.crops.len(), step: 6) {
      block(width: 100%, breakable: false, inset: (left: 25mm + 8pt),
        mosaic(row.crops.slice(start, calc.min(start + 6, row.crops.len()))),
      )
    }
    line(length: 100%, stroke: 0.6pt + rgb("#d8e8df"))
  }
}

= Anexo de faltantes
#if data.set_code == none [
  La completitud y los faltantes se calculan para cajas con un set oficial.
] else if data.missing.len() == 0 [
  No hay faltantes.
] else [
  #table(
    columns: (25mm, 1fr, 36mm, 21mm), inset: 5pt, align: (left, left, left, right),
    stroke: (left: none, right: none, top: none, bottom: 0.6pt + rgb("#d8e8df")),
    table.header([*Código*], [*Pieza*], [*Color*], [*Faltan*]),
    ..data.missing.map(row => (row.number, row.name, row.color_name, str(row.missing))).flatten()
  )
]
