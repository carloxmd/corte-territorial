CORTE TERRITORIAL 0.5.0 (terrain cross-sections)
QGIS plugin. Developed by MSc. Arq. Carlos Morales Dávila, with AI assistance.
Source code and new versions: https://github.com/carloxmd/corte-territorial
Versión en español: LEEME.txt

The plugin interface is in Spanish. This guide quotes each label as it appears on screen, followed by its meaning.

WHAT IT DOES
Draws terrain sections from a DEM, either a single one or several in parallel, and highlights the part that crosses an
area: a plot, a zone or any polygon. It measures each crossing and lays out a sheet for Illustrator, InDesign or AutoCAD.

REQUIREMENTS
QGIS 3.34 or later within the 3.x series. Tested on 3.34 and 3.44; not tested on QGIS 4. Nothing else to install.
A DEM loaded in the project and, to highlight an area, a layer of polygons or closed lines.

INSTALL
1. In QGIS: Plugins > Manage and Install Plugins > Install from ZIP.
2. Choose corte_territorial-0.5.0.zip and click Install Plugin. It replaces any earlier version.
3. A new button appears on the toolbar. Click it to open the panel at the bottom of the window.
   If the button is missing, tick "Corte Territorial" in the Installed tab.

SINGLE SECTION: "Un corte"
1. In "Trazo" (line), choose the DEM and click "Dibujar línea" (draw line): click to add each vertex, right-click to
   finish, Esc to start again. You can also select a line in a layer and click "Usar línea seleccionada" (use selected
   line).
2. In "Capas" (layers), add the area to highlight. Polygons and boundaries drawn as closed lines both work.
   Type the name to show on the sheet or choose a field; otherwise the layer name is used.
   Under "Referencias" (references) you can add roads, rivers or boundaries: each crossing point is labelled.
3. In "Lámina" (sheet), set the title, size, scale and vertical exaggeration. With "Automática" (automatic) the plugin
   picks values that fit.
4. Click "Exportar" (export).

SERIAL SECTIONS: "Cortes en serie"
1. Click "Dibujar cuadrante" (draw quadrant). Two clicks set the starting side; the third sets the depth.
2. Set "Distancia" (spacing between sections) and, if needed, another "Lado de partida" (starting side). The maximum is
   60 sections.
   Instead of a quadrant you can click "Usar capa de líneas" (use line layer): each line in the layer becomes a section.
   If some lines are selected, only those are used. Spacing, starting side and rotation do not apply in this case.
3. To adjust the quadrant, drag its interior to move it, a corner to resize it, or the circle to rotate it. If you have
   used another map tool, click "Mover o girar" (move or rotate) to come back.
   The lines follow while you drag; the profiles are recalculated when you release.
4. In the list on the right, untick the sections you do not want. Click a section to highlight it on the map;
   double-click it, in the list or on the sheet, to enlarge it.
   With "Renombrar en orden los cortes incluidos" (rename included sections in order), letters are assigned only to the
   sections that remain, with no gaps. If you change the selection later, the letters change too: settle it before you
   deliver a sheet.
5. All sections share the same scale, exaggeration and elevation range. If they do not fit, the sheet continues on
   another page.

VIEWING DIRECTION
In the profile, A is on the left and A' on the right. The short tick at both ends of each section, on the map and on the
location plan, points towards the viewing direction; the sheet also states it in words. "Invertir sentido" (reverse
direction) flips it.
If the line has bends or the sections do not all face the same way, the sheet reads "Vista variable" (variable view).
You can remove the location plan in the "3. Lámina" tab; without it, the profile uses the full width.

SAVE, REOPEN AND SHARE
"Guardar corte" (save section) writes a GeoPackage (.gpkg) with the lines, the quadrant and all the settings. If you
choose an existing file, the section is added to it; nothing already there is deleted.
"Abrir corte guardado" (open saved section) lists the sections in the file and restores the one you choose.
- The file does not contain the DEM or the other layers: it stores their names and paths. If they are not in the project,
  the plugin offers to add them. It looks next to the .gpkg first, so to share your work, copy everything into one folder.
- Profiles are recalculated on reopening. If the DEM or the areas have changed, so will the result.
- Anyone without the plugin can load the .gpkg in QGIS and see the lines and quadrants. If they edit the lines there, open
  them with "Usar capa de líneas"; "Abrir corte guardado" restores the original line.

EXPORT
SVG   Illustrator: editable text and one group per type of element. For a series, one file per page.
PDF   InDesign or printing: vector, with all pages.
PNG   300 dpi.
DXF   AutoCAD, in metres. X = distance, Y = elevation. In a series, each section is shifted down by a round value noted in
      the drawing (for example, Y = cota - 450, where "cota" is elevation). The standard option keeps the true vertical
      scale.
CSV   Two tables: the profile point by point, and the areas crossed.
For a series you can also export one file per section, or the section lines as a temporary layer.

HOW IT MEASURES
Distances are horizontal, in metres, in the WGS 84 UTM zone of the line. The DEM is not reprojected.
Elevations are interpolated from the four neighbouring cells, with one point per cell plus the entry and exit of each area.
"Desnivel" (elevation difference) = exit elevation minus entry elevation.
"Pendiente media" (average slope) = elevation difference / horizontal length.

LIMITATIONS
Intended for reading the terrain at a territorial scale. It does not replace a topographic survey.
The plugin warns you when a crossing covers fewer than 10 DEM cells; that threshold is the author's own criterion.
Lines and quadrants are not saved with the QGIS project: use "Guardar corte".
Contour lines on the location plan are approximate.

LICENCE
MIT. The full text is in the LICENSE file.
