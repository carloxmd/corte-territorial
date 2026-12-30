# Corte Territorial · Plugin para QGIS

[Español](#corte-territorial--plugin-para-qgis) · [English](#english)

Dibuja cortes de terreno a partir de un DEM y marca la parte que cruza un área: un predio, una zona o cualquier polígono. Mide cada cruce y arma una lámina lista para Illustrator, InDesign o AutoCAD.

![Lámina de un solo corte](docs/lamina-un-corte.png)

![Lámina de cortes en serie](docs/lamina-serie.png)

*Ejemplos con un terreno ficticio. También en [PDF](docs/ejemplo.pdf).*

## Qué hace

- **Un corte:** dibuja una línea en el mapa o usa una que ya tengas.
- **Cortes en serie:** dibuja un cuadrante, elige el lado de partida y la distancia, y genera cortes paralelos (hasta 60). El cuadrante se mueve, se gira y cambia de tamaño en el mapa. También puedes usar las líneas de una capa.
- **Áreas y referencias:** marca uno o varios polígonos y rotula los cruces con vías, ríos o límites.
- **Medidas:** longitud, cotas, desnivel y pendiente media de cada cruce.
- **Lámina con vista previa:** A4 o A3, con escala y exageración vertical automáticas o fijas, plano de ubicación y sentido de vista.
- **Exporta** a SVG con textos editables, PDF, PNG a 300 dpi, DXF en metros y CSV.
- **Guarda y reabre** los cortes en un GeoPackage que se puede compartir.

## Instalar

1. Descarga `corte_territorial-0.5.0.zip` desde [Releases](https://github.com/carloxmd/corte-territorial/releases).
2. En QGIS: *Complementos > Administrar e instalar complementos > Instalar a partir de ZIP*.
3. Pulsa el botón nuevo en la barra de herramientas. El panel se abre abajo.

No uses *Code > Download ZIP*: ese archivo trae todo el repositorio y QGIS no lo instala.

Las instrucciones de uso están en [LEEME.txt](corte_territorial/LEEME.txt).

## Compatibilidad

Declara compatibilidad con QGIS 3.34 a 3.99. Las pruebas automáticas se ejecutaron en QGIS 3.34.4 y 3.44.14 sobre Linux. No está probado en QGIS 4. No necesita instalar nada adicional.

## Cómo se mide

Las distancias son horizontales, en metros, en la zona UTM WGS 84 de la línea. El DEM no se reproyecta: las cotas se interpolan entre las cuatro celdas vecinas. El desnivel es la cota de salida menos la de entrada, y la pendiente media es el desnivel entre la longitud horizontal.

## Límites

Sirve para lectura territorial. **No reemplaza un levantamiento topográfico ni es apto para diseño o movimiento de tierras.** El plugin avisa cuando un cruce abarca menos de 10 celdas del DEM; ese umbral es un criterio propio.

## Estructura

```
corte_territorial/     el plugin
  nucleo.py            cálculo del perfil y de los cruces
  serie.py             cuadrante, líneas paralelas y lámina comparativa
  lamina.py            lámina de un corte y salidas PNG, PDF y SVG
  plano.py             plano de ubicación y sentido de vista
  datos.py             CSV y DXF
  archivo.py           cortes guardados en GeoPackage
  mapa.py, panel.py    herramientas del mapa e interfaz
pruebas/               pruebas con superficies de resultado conocido
docs/                  ejemplos
```

Para ejecutar las pruebas, con el Python de QGIS: `python pruebas/test_corte.py`

## Licencia

[MIT](LICENSE). Desarrollado por MSc. Arq. Carlos Morales Dávila, con apoyo de IA.

---

## English

**Corte Territorial** is a QGIS plugin that draws terrain cross-sections from a DEM and highlights the part that crosses an area: a plot, a zone or any polygon. It measures each crossing and lays out a sheet ready for Illustrator, InDesign or AutoCAD.

- **Single section:** draw a line on the map or use an existing one.
- **Serial sections:** draw a quadrant, choose the starting side and the spacing, and get up to 60 parallel sections. You can move, rotate and resize the quadrant on the map, or use the lines of a layer instead.
- **Areas and references:** highlight one or more polygons and label crossings with roads, rivers or boundaries.
- **Measurements:** length, elevations, elevation difference and average slope of each crossing.
- **Sheet with live preview:** A4 or A3, automatic or fixed scale and vertical exaggeration, location plan and viewing direction.
- **Exports** to SVG with editable text, PDF, PNG at 300 dpi, DXF in metres and CSV.
- **Saves and reopens** sections in a GeoPackage you can share.

**Install:** download `corte_territorial-0.5.0.zip` from [Releases](https://github.com/carloxmd/corte-territorial/releases), then in QGIS go to *Plugins > Manage and Install Plugins > Install from ZIP*. Do not use *Code > Download ZIP*.

**Compatibility:** declared for QGIS 3.34 to 3.99. Automated tests were run on QGIS 3.34.4 and 3.44.14 on Linux. Not tested on QGIS 4. No external dependencies.

**Language:** the interface is in Spanish. The [English guide](corte_territorial/README.txt) explains every label.

**Limitations:** intended for reading the terrain at a territorial scale. It does not replace a topographic survey and is not suitable for design or earthworks.

**Licence:** [MIT](LICENSE).
