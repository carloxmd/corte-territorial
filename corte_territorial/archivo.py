"""Cortes guardados en un GeoPackage: líneas y cuadrantes visibles en QGIS, y la configuración para reabrirlos."""
import json
import os
from datetime import datetime

from osgeo import gdal, ogr, osr
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject, QgsProviderRegistry, QgsRasterLayer, QgsVectorLayer

from .nucleo import ErrorCorte

VERSION = 1
TABLA, LINEAS, CUADRANTES = 'cortes_guardados', 'lineas_de_corte', 'cuadrantes'
CAMPOS = {
    TABLA: [('nombre', 'S'), ('contenido', 'S'), ('fecha', 'S'), ('dem', 'S'), ('configuracion', 'S')],
    LINEAS: [('nombre', 'S'), ('corte', 'S'), ('longitud_m', 'R'), ('area_cruzada_m', 'R'), ('incluido', 'I'), ('fecha', 'S')],
    CUADRANTES: [('nombre', 'S'), ('distancia_m', 'R'), ('cortes', 'I'), ('fecha', 'S')],
}
TIPOS = {'S': ogr.OFTString, 'R': ogr.OFTReal, 'I': ogr.OFTInteger}


# Sistema de coordenadas ----------------------------------------------------
def crs_a_texto(crs):
    return crs.authid() or crs.toWkt()


def crs_de_texto(t):
    crs = QgsCoordinateReferenceSystem(t)
    if not crs.isValid():
        crs = QgsCoordinateReferenceSystem.fromWkt(t)
    if not crs.isValid():
        raise ErrorCorte('El corte guardado tiene un sistema de coordenadas que QGIS no reconoce.')
    return crs


# Archivo ---------------------------------------------------------------------
def _abrir(ruta, escribir=False):
    try:
        with open(ruta, 'rb') as f:
            es_sqlite = f.read(15) == b'SQLite format 3'
        ds = gdal.OpenEx(ruta, gdal.OF_VECTOR | (gdal.OF_UPDATE if escribir else 0), ['GPKG']) if es_sqlite else None
    except (OSError, RuntimeError):
        ds = None
    if ds is None:
        raise ErrorCorte('No se pudo abrir «%s». Debe ser un GeoPackage (.gpkg) y no estar bloqueado por otro programa.' % os.path.basename(ruta))
    return ds


def _capa(ds, nombre):
    try:
        return ds.GetLayerByName(nombre)
    except RuntimeError:
        return None


def _tabla(ds, ruta):
    t = _capa(ds, TABLA)
    if t is None or t.GetLayerDefn().GetFieldIndex('configuracion') < 0:
        raise ErrorCorte('«%s» no contiene cortes guardados con este plugin.' % os.path.basename(ruta))
    return t


def listar(ruta):
    """[{nombre, contenido, fecha, dem}], del más reciente al más antiguo."""
    ds = _abrir(ruta)
    filas = [{c: f.GetField(c) or '' for c in ('nombre', 'contenido', 'fecha', 'dem')} for f in _tabla(ds, ruta)]
    return sorted(filas, key=lambda x: x['fecha'], reverse=True)


def nombres(ruta):
    """Nombres ya usados; vacío si el archivo no existe o todavía no tiene cortes."""
    if not os.path.exists(ruta):
        return []
    ds = _abrir(ruta)
    return [f.GetField('nombre') for f in _tabla(ds, ruta)] if _capa(ds, TABLA) is not None else []


def leer(ruta, nombre):
    ds = _abrir(ruta)
    for f in _tabla(ds, ruta):
        if f.GetField('nombre') == nombre:
            try:
                c = json.loads(f.GetField('configuracion'))
                version = c['version']
            except (TypeError, ValueError, KeyError):
                raise ErrorCorte('El corte «%s» está dañado y no se puede abrir.' % nombre)
            if version > VERSION:
                raise ErrorCorte('Este corte se guardó con una versión más reciente del plugin. Actualízalo para abrirlo.')
            return c
    raise ErrorCorte('El corte «%s» ya no está en el archivo.' % nombre)


def guardar(ruta, nombre, contenido, dem, config, crs, lineas, cuadrante=None, distancia=None):
    """Agrega el corte, o reemplaza al del mismo nombre. No toca nada más del archivo.

    lineas: [(rótulo, [puntos], longitud, área cruzada, incluido)], en el sistema crs.
    """
    try:
        _guardar(ruta, nombre, contenido, dem, config, crs, lineas, cuadrante, distancia)
    except RuntimeError as e:
        raise ErrorCorte('No se pudo guardar en «%s»: %s' % (os.path.basename(ruta), e))


def _guardar(ruta, nombre, contenido, dem, config, crs, lineas, cuadrante, distancia):
    if os.path.exists(ruta):
        ds = _abrir(ruta, True)
    else:
        ds = gdal.GetDriverByName('GPKG').Create(ruta, 0, 0, 0, gdal.GDT_Unknown)
        if ds is None:
            raise ErrorCorte('No se pudo crear «%s». Revisa que tengas permiso para escribir en esa carpeta.' % ruta)
    for t in CAMPOS:
        capa = _capa(ds, t)
        if capa is not None and any(capa.GetLayerDefn().GetFieldIndex(c) < 0 for c, _ in CAMPOS[t]):
            raise ErrorCorte('El archivo ya tiene una capa «%s» que no es de este plugin. Elige otro archivo.' % t)
    if ds.StartTransaction() != ogr.OGRERR_NONE:
        raise ErrorCorte('El archivo está en uso por otro programa. Ciérralo e inténtalo de nuevo.')
    bien = False
    try:
        capas = {}
        for t, tipo in ((TABLA, ogr.wkbNone), (LINEAS, ogr.wkbLineString), (CUADRANTES, ogr.wkbPolygon)):
            capa = _capa(ds, t)
            if capa is None:
                sr = None
                if tipo != ogr.wkbNone:
                    sr = osr.SpatialReference()
                    sr.SetFromUserInput(crs_a_texto(crs))
                capa = ds.CreateLayer(t, sr, tipo)
                if capa is None:
                    raise ErrorCorte('No se pudo escribir en el archivo.')
                for c, k in CAMPOS[t]:
                    capa.CreateField(ogr.FieldDefn(c, TIPOS[k]))
            capas[t] = capa
            capa.SetAttributeFilter("nombre = '%s'" % nombre.replace("'", "''"))
            for i in [f.GetFID() for f in capa]:
                capa.DeleteFeature(i)
            capa.SetAttributeFilter(None)

        def agrega(t, valores, puntos=None, poligono=False):
            capa = capas[t]
            f = ogr.Feature(capa.GetLayerDefn())
            for (c, _), v in zip(CAMPOS[t], valores):
                if v is not None:
                    f.SetField(c, v)
            if puntos:
                g = QgsGeometry.fromPolygonXY([puntos]) if poligono else QgsGeometry.fromPolylineXY(puntos)
                sr = capa.GetSpatialRef()
                destino = QgsCoordinateReferenceSystem.fromWkt(sr.ExportToWkt()) if sr else crs
                if destino.isValid() and destino != crs:
                    g.transform(QgsCoordinateTransform(crs, destino, QgsProject.instance()))
                f.SetGeometryDirectly(ogr.CreateGeometryFromWkb(bytes(g.asWkb())))
            if capa.CreateFeature(f) != ogr.OGRERR_NONE:
                raise ErrorCorte('No se pudo escribir en el archivo.')

        fecha = datetime.now().strftime('%Y-%m-%d %H:%M')
        agrega(TABLA, [nombre, contenido, fecha, dem, json.dumps(dict(config, version=VERSION), ensure_ascii=False)])
        for rotulo, puntos, largo, cruzado, incluido in lineas:
            agrega(LINEAS, [nombre, rotulo, largo, cruzado, int(incluido), fecha], puntos)
        if cuadrante:
            agrega(CUADRANTES, [nombre, distancia, len(lineas), fecha], cuadrante + cuadrante[:1], True)
        bien = ds.CommitTransaction() == ogr.OGRERR_NONE
        if not bien:
            raise ErrorCorte('No se pudo escribir en el archivo.')
    finally:
        if not bien:
            ds.RollbackTransaction()


# Capas usadas ----------------------------------------------------------------
def referencia(capa, ruta):
    """Datos para volver a encontrar la capa. La ruta solo se guarda si es un archivo del disco."""
    r = {'id': capa.id(), 'nombre': capa.name(), 'proveedor': capa.providerType()}
    if r['proveedor'] in ('gdal', 'ogr'):
        partes = QgsProviderRegistry.instance().decodeUri(r['proveedor'], capa.source())
        archivo = partes.get('path') or ''
        if os.path.isfile(archivo):
            r['archivo'] = os.path.abspath(archivo)
            r['subcapa'] = partes.get('layerName') or ''
            try:
                r['relativa'] = os.path.relpath(archivo, os.path.dirname(os.path.abspath(ruta))).replace('\\', '/')
            except ValueError:      # otra unidad de disco
                pass
    return r


def _misma_clase(capa, r):
    return isinstance(capa, QgsRasterLayer) if r['clase'] == 'raster' else isinstance(capa, QgsVectorLayer)


def en_proyecto(r):
    """La capa del proyecto que corresponde: misma identidad, mismo archivo o, si es única, mismo nombre."""
    capas = [c for c in QgsProject.instance().mapLayers().values() if _misma_clase(c, r) and c.isValid()]
    capa = next((c for c in capas if c.id() == r['id']), None)
    if capa:
        return capa
    if r.get('archivo'):
        for c in capas:
            if c.providerType() == r['proveedor']:
                q = QgsProviderRegistry.instance().decodeUri(c.providerType(), c.source())
                if os.path.normcase(os.path.abspath(q.get('path') or '')) == os.path.normcase(r['archivo']) and (q.get('layerName') or '') == r.get('subcapa', ''):
                    return c
    iguales = [c for c in capas if c.name() == r['nombre']]
    return iguales[0] if len(iguales) == 1 else None


def cargar(r, ruta):
    """Agrega la capa al proyecto desde su archivo. Busca primero junto al GeoPackage."""
    rutas = [os.path.join(os.path.dirname(os.path.abspath(ruta)), x) for x in (r.get('relativa'), os.path.basename((r.get('archivo') or '').replace('\\', '/'))) if x]
    for archivo in rutas + [r.get('archivo') or '']:
        if archivo and os.path.isfile(archivo):
            archivo = os.path.normpath(archivo)
            if r['clase'] == 'raster':
                capa = QgsRasterLayer(archivo, r['nombre'])
            else:
                capa = QgsVectorLayer(archivo + ('|layername=' + r['subcapa'] if r.get('subcapa') else ''), r['nombre'], 'ogr')
            if capa.isValid():
                return QgsProject.instance().addMapLayer(capa)
    return None
