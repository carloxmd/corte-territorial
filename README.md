# Corte Territorial · Plugin para QGIS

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

1. Descarga [corte_territorial-0.5.0.zip](descargas/corte_territorial-0.5.0.zip) (botón **Download raw file**).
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
descargas/             ZIP instalable
docs/                  ejemplos
```

Para ejecutar las pruebas, con el Python de QGIS: `python pruebas/test_corte.py`

## Licencia

[MIT](LICENSE). Desarrollado por MSc. Arq. Carlos Morales Dávila, con apoyo de IA.
