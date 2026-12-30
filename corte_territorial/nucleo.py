"""Cálculo del corte: línea, cotas, tramos y cruces. No depende de la interfaz.

Todo se mide en metros, en la zona UTM (WGS 84) que corresponde a la línea.
Las cotas se leen del DEM original, sin reproyectarlo.
"""
import math
from dataclasses import dataclass, field

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeatureRequest,
    QgsGeometry, QgsPointXY, QgsRectangle, QgsRenderContext, QgsWkbTypes)

TOL = 0.01            # m; por debajo de esto un tramo es solo un contacto
MIN_CELDAS = 10       # umbral del aviso de resolución (criterio propio, editable)
MAX_PUNTOS = 20000


class ErrorCorte(Exception):
    """Problema que se le explica al usuario."""


@dataclass
class Tramo:
    capa: str
    nombre: str
    color: str
    nivel: int
    ini: float
    fin: float
    z_ini: float = None
    z_fin: float = None
    z_min: float = None
    z_max: float = None
    celdas: float = 0
    vacios: bool = False
    num: int = 0
    orden: int = 0        # posición de su capa en la lista de áreas

    @property
    def longitud(self):
        return self.fin - self.ini

    @property
    def desnivel(self):
        return None if self.z_ini is None or self.z_fin is None else self.z_fin - self.z_ini

    @property
    def pendiente(self):
        return None if self.desnivel is None else self.desnivel / self.longitud * 100


@dataclass
class Cruce:
    capa: str
    nombre: str
    color: str
    d: float
    z: float = None


@dataclass
class Corte:
    puntos: list            # (distancia, cota o None, este, norte)
    tramos: list
    cruces: list
    longitud: float
    celda: float
    crs: str
    crs_nombre: str
    dem: str
    rumbos: tuple
    avisos: list = field(default_factory=list)

    def cotas(self):
        return [p[1] for p in self.puntos if p[1] is not None]

    def cruzado(self):
        """Longitud dentro de alguna área, sin contar dos veces las que se superponen."""
        total, hasta = 0, 0
        for t in sorted(self.tramos, key=lambda t: t.ini):
            total += max(0, t.fin - max(t.ini, hasta))
            hasta = max(hasta, t.fin)
        return total


def crs_metrico(linea, crs, contexto):
    """Zona UTM WGS 84 del centro de la línea."""
    if not crs.isValid():
        raise ErrorCorte('La línea no tiene un sistema de coordenadas definido.')
    geo = QgsCoordinateReferenceSystem('EPSG:4326')
    c = QgsCoordinateTransform(crs, geo, contexto).transform(linea.boundingBox().center())
    zona = min(60, max(1, int((c.x() + 180) // 6) + 1))
    return QgsCoordinateReferenceSystem('EPSG:%d' % ((32700 if c.y() < 0 else 32600) + zona))


class Dem:
    """Lectura bilineal del DEM por bloques, sobre su propia cuadrícula."""
    LADO = 256

    def __init__(self, capa, banda=1):
        self.p = capa.dataProvider()
        self.banda = banda
        self.nx, self.ny = self.p.xSize(), self.p.ySize()
        if not capa.crs().isValid():
            raise ErrorCorte('El DEM no tiene un sistema de coordenadas definido.')
        if self.nx <= 0 or self.ny <= 0:
            raise ErrorCorte('La capa elegida como DEM no tiene celdas propias (¿es un mapa web?).')
        e = self.p.extent()
        self.x0, self.y1 = e.xMinimum(), e.yMaximum()
        self.dx, self.dy = e.width() / self.nx, e.height() / self.ny
        self.bloques = {}

    def _celda(self, col, fila):
        clave = (col // self.LADO, fila // self.LADO)
        if clave not in self.bloques:
            c0, f0 = clave[0] * self.LADO, clave[1] * self.LADO
            n, m = min(self.LADO, self.nx - c0), min(self.LADO, self.ny - f0)
            r = QgsRectangle(self.x0 + c0 * self.dx, self.y1 - (f0 + m) * self.dy,
                             self.x0 + (c0 + n) * self.dx, self.y1 - f0 * self.dy)
            self.bloques[clave] = self.p.block(self.banda, r, n, m)
        b = self.bloques[clave]
        f, c = fila % self.LADO, col % self.LADO
        if not b.isValid() or b.isNoData(f, c):
            return None
        v = b.value(f, c)
        return v if math.isfinite(v) else None

    def cota(self, x, y):
        u, v = (x - self.x0) / self.dx, (self.y1 - y) / self.dy
        if not (0 <= u <= self.nx and 0 <= v <= self.ny):
            return None
        # Coordenadas respecto de los centros de celda; en el borde se usa la celda extrema.
        u, v = min(max(u - .5, 0), self.nx - 1), min(max(v - .5, 0), self.ny - 1)
        c, f = int(u), int(v)
        a, b = u - c, v - f
        z = 0
        for dc, df, w in ((0, 0, (1 - a) * (1 - b)), (1, 0, a * (1 - b)), (0, 1, (1 - a) * b), (1, 1, a * b)):
            if w > 1e-9:
                q = self._celda(c + dc, f + df)
                if q is None:
                    return None
                z += w * q
        return z


def _segmentos(vertices):
    """[(inicio acumulado, longitud, p, q)] de la polilínea."""
    salida, d = [], 0
    for p, q in zip(vertices, vertices[1:]):
        n = math.hypot(q.x() - p.x(), q.y() - p.y())
        if n > 1e-6:
            salida.append((d, n, p, q))
            d += n
    return salida


def _intervalos(segmentos, poligono):
    """Tramos [ini, fin] de la línea dentro del polígono, segmento por segmento."""
    crudos = []
    for d, n, p, q in segmentos:
        corte = QgsGeometry.fromPolylineXY([p, q]).intersection(poligono)
        if corte.isNull():
            continue
        for parte in corte.asGeometryCollection() if corte.isMultipart() else [corte]:
            if parte.type() == QgsWkbTypes.GeometryType.LineGeometry and not parte.isEmpty():
                v = [d + math.hypot(w.x() - p.x(), w.y() - p.y()) for w in parte.vertices()]
                crudos.append((min(v), max(v)))
    unidos = []
    for a, b in sorted(crudos):
        if unidos and a <= unidos[-1][1] + 1e-4:
            unidos[-1][1] = max(unidos[-1][1], b)
        else:
            unidos.append([a, b])
    return [(a, b) for a, b in unidos if b - a > TOL]


def _puntos_cruce(segmentos, geom):
    if geom.type() == QgsWkbTypes.GeometryType.PolygonGeometry:
        geom = QgsGeometry(geom.constGet().boundary())
    ds = []
    for d, n, p, q in segmentos:
        corte = QgsGeometry.fromPolylineXY([p, q]).intersection(geom)
        if corte.isNull() or corte.isEmpty():
            continue
        for parte in corte.asGeometryCollection() if corte.isMultipart() else [corte]:
            v = [d + math.hypot(w.x() - p.x(), w.y() - p.y()) for w in parte.vertices()]
            if v:
                ds.append(sum(v) / len(v))
    salida = []
    for x in sorted(ds):
        if not salida or x - salida[-1] > TOL:
            salida.append(x)
    return salida


def _como_poligono(geom):
    """Acepta polígonos y líneas cerradas (un perímetro dibujado como línea)."""
    if geom.type() == QgsWkbTypes.GeometryType.PolygonGeometry:
        return geom if geom.isGeosValid() else geom.makeValid()
    if geom.type() != QgsWkbTypes.GeometryType.LineGeometry:
        return None
    partes = geom.asGeometryCollection() if geom.isMultipart() else [geom]
    anillos = []
    for parte in partes:
        v = [QgsPointXY(w) for w in parte.vertices()]
        if len(v) > 3 and v[0].distance(v[-1]) <= TOL:
            anillos.append(QgsGeometry.fromPolygonXY([v[:-1] + [v[0]]]).makeValid())
    return QgsGeometry.unaryUnion(anillos) if anillos else None


def _entidades(cfg, linea_utm, utm, contexto):
    """Genera (entidad, geometría en UTM, nombre, color) de una capa que toca la línea."""
    capa = cfg['capa']
    if not capa.crs().isValid():
        raise ErrorCorte('La capa «%s» no tiene un sistema de coordenadas definido.' % capa.name())
    ida = QgsCoordinateTransform(capa.crs(), utm, contexto)
    caja = linea_utm.boundingBox()
    caja.grow(1)
    zona = ida.transformBoundingBox(caja, QgsCoordinateTransform.TransformDirection.ReverseTransform)
    pedido = QgsFeatureRequest().setFilterRect(zona)
    render = None
    if cfg.get('simbologia') and capa.renderer():
        ctx = QgsRenderContext()
        ctx.expressionContext().appendScopes(_ambitos(capa))
        render = capa.renderer().clone()
        render.startRender(ctx, capa.fields())
    ids = set(capa.selectedFeatureIds()) if cfg.get('seleccion') else None
    try:
        for ent in capa.getFeatures(pedido):
            if ids is not None and ent.id() not in ids:
                continue
            g = QgsGeometry(ent.geometry())
            if g.isNull() or g.isEmpty():
                continue
            g.transform(ida)
            nombre = cfg.get('rotulo', '')
            if not nombre and cfg.get('campo') and capa.fields().lookupField(cfg['campo']) >= 0:
                v = ent[cfg['campo']]
                nombre = '' if v is None or str(v) == 'NULL' else str(v).strip()
            color = cfg['color']
            if render:
                ctx.expressionContext().setFeature(ent)
                s = render.symbolForFeature(ent, ctx)
                if s:
                    color = s.color().name()
            yield ent, g, nombre or capa.name(), color
    finally:
        if render:
            render.stopRender(ctx)


def _ambitos(capa):
    from qgis.core import QgsExpressionContextUtils
    return QgsExpressionContextUtils.globalProjectLayerScopes(capa)


def _niveles(grupos):
    """Nivel de dibujo de cada tramo. Cada capa ocupa un mismo nivel; si choca con una anterior, sube."""
    ocupados = []
    choca = lambda t, k: k < len(ocupados) and any(t.ini < b - TOL and t.fin > a + TOL for a, b in ocupados[k])
    for tramos in grupos:
        base = 0
        while any(choca(t, base) for t in tramos):
            base += 1
        for t in tramos:
            t.nivel = base
            while choca(t, t.nivel):     # superposición dentro de la propia capa
                t.nivel += 1
            while len(ocupados) <= t.nivel:
                ocupados.append([])
            ocupados[t.nivel].append((t.ini, t.fin))


def _rumbo(p, q):
    a = math.degrees(math.atan2(q.x() - p.x(), q.y() - p.y())) % 360
    return ['N', 'NE', 'E', 'SE', 'S', 'SO', 'O', 'NO'][int((a + 22.5) // 45) % 8]


def calcular(linea, crs_linea, dem, contexto, areas=(), referencias=(), banda=1, metrico=None, lector=None, max_puntos=MAX_PUNTOS):
    """Devuelve un Corte. areas y referencias: dicts con capa, campo, color, simbologia, seleccion."""
    avisos = []
    utm = metrico or crs_metrico(linea, crs_linea, contexto)
    linea = QgsGeometry(linea)
    linea.transform(QgsCoordinateTransform(crs_linea, utm, contexto))
    segs = _segmentos([QgsPointXY(v) for v in linea.vertices()])
    if not segs:
        raise ErrorCorte('La línea de corte no tiene longitud.')
    total = segs[-1][0] + segs[-1][1]
    lector = lector or Dem(dem, banda)
    a_dem = QgsCoordinateTransform(utm, dem.crs(), contexto)
    de_dem = QgsCoordinateTransform(dem.crs(), utm, contexto)

    # Tamaño real de la celda, medido en el centro de la línea.
    m = segs[len(segs) // 2]
    c = a_dem.transform(QgsPointXY((m[2].x() + m[3].x()) / 2, (m[2].y() + m[3].y()) / 2))
    o = de_dem.transform(c)
    celda = min(o.distance(de_dem.transform(QgsPointXY(c.x() + lector.dx, c.y()))),
                o.distance(de_dem.transform(QgsPointXY(c.x(), c.y() + lector.dy))))

    grupos = []
    for orden, cfg in enumerate(areas):
        abiertas, propios = 0, []
        for ent, g, nombre, color in _entidades(cfg, linea, utm, contexto):
            pol = _como_poligono(g)
            if pol is None:
                abiertas += 1
                continue
            propios += [Tramo(cfg['capa'].name(), nombre, color, 0, a, b, orden=orden) for a, b in _intervalos(segs, pol)]
        if abiertas:
            avisos.append('«%s»: %d línea(s) abierta(s) no encierran un área y se omitieron.' % (cfg['capa'].name(), abiertas))
        if not propios:
            avisos.append('La línea no cruza ningún área de «%s».' % cfg['capa'].name())
        grupos.append(sorted(propios, key=lambda t: t.ini))
    _niveles(grupos)
    tramos = sorted((t for g in grupos for t in g), key=lambda t: (t.ini, t.nivel))

    cruces = []
    for cfg in referencias:
        for ent, g, nombre, color in _entidades(cfg, linea, utm, contexto):
            cruces += [Cruce(cfg['capa'].name(), nombre, color, d) for d in _puntos_cruce(segs, g)]
    cruces.sort(key=lambda k: k.d)

    paso = celda
    if total / paso > max_puntos:
        paso = total / max_puntos
        avisos.append('La línea es muy larga: se tomó un punto cada %.1f m.' % paso)
    ds = {0.0, total} | {s[0] for s in segs} | {i * paso for i in range(1, int(total / paso) + 1)}
    for t in tramos:
        ds |= {t.ini, t.fin}
    ds |= {k.d for k in cruces}

    puntos, cota_en, i = [], {}, 0
    for d in sorted(ds):
        if d > total:
            continue
        while i < len(segs) - 1 and d > segs[i][0] + segs[i][1]:
            i += 1
        d0, n, p, q = segs[i]
        f = min(1, (d - d0) / n)
        x, y = p.x() + (q.x() - p.x()) * f, p.y() + (q.y() - p.y()) * f
        w = a_dem.transform(QgsPointXY(x, y))
        z = lector.cota(w.x(), w.y())
        cota_en[d] = z
        puntos.append((d, z, x, y))
    if all(p[1] is None for p in puntos):
        raise ErrorCorte('La línea de corte cae fuera del DEM o en una zona sin datos.')
    if any(p[1] is None for p in puntos):
        avisos.append('El DEM no tiene datos en parte de la línea: el perfil se interrumpe ahí.')

    for n, t in enumerate(tramos, 1):
        t.num = n
        t.z_ini, t.z_fin = cota_en.get(t.ini), cota_en.get(t.fin)
        zs = [p[1] for p in puntos if t.ini <= p[0] <= t.fin]
        t.vacios = any(z is None for z in zs)
        zs = [z for z in zs if z is not None]
        if zs:
            t.z_min, t.z_max = min(zs), max(zs)
        t.celdas = t.longitud / celda
    for k in cruces:
        k.z = cota_en.get(k.d)
    pocos = [str(t.num) for t in tramos if t.celdas < MIN_CELDAS]
    if pocos:
        avisos.append('Área(s) cruzada(s) %s: menos de %d celdas del DEM (%.0f m por celda). Lectura territorial, no apta para diseño.'
                      % (', '.join(pocos), MIN_CELDAS, celda))
    a, b = segs[0][2], segs[-1][3]
    if a.distance(b) < 1:
        rumbos = ('', '')
    else:
        rumbos = (_rumbo(b, a), _rumbo(a, b))
    return Corte(puntos, tramos, cruces, total, celda, utm.authid(), utm.description().replace('zone', 'zona'), dem.name(), rumbos, avisos)
