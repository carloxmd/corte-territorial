"""Cortes en serie: cuadrante, líneas paralelas, cálculo y lámina comparativa."""
import math
import re
from dataclasses import dataclass
from datetime import date

from osgeo import gdal, ogr
from qgis.core import QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsRectangle

from . import nucleo, plano
from .lamina import (
    ESCALAS, EXAGERACIONES, GRIS, SUAVE, TAMANOS, TINTA, Lamina, ancho_texto, legible, n, paso_redondo, recorta)

MAX_CORTES = 60
PUNTOS_POR_CORTE = 1500


class Cuadrante:
    """Rectángulo en coordenadas UTM. esquinas[0]-esquinas[1] es el primer lado que se dibujó."""
    MINIMO = 5.0

    def __init__(self, esquinas, crs):
        self.e, self.crs = [QgsPointXY(p) for p in esquinas], crs

    @classmethod
    def de_tres_puntos(cls, a, b, c, crs):
        w = a.distance(b)
        if w < cls.MINIMO:
            return None
        nx, ny = -(b.y() - a.y()) / w, (b.x() - a.x()) / w
        h = (c.x() - a.x()) * nx + (c.y() - a.y()) * ny
        if abs(h) < cls.MINIMO:
            return None
        return cls([a, b, QgsPointXY(b.x() + nx * h, b.y() + ny * h), QgsPointXY(a.x() + nx * h, a.y() + ny * h)], crs)

    def centro(self):
        return QgsPointXY(sum(p.x() for p in self.e) / 4, sum(p.y() for p in self.e) / 4)

    def poligono(self):
        return QgsGeometry.fromPolygonXY([self.e + self.e[:1]])

    def giro(self):
        """Ángulo del primer lado respecto del eje este-oeste, entre -90 y 90 grados."""
        a = math.degrees(math.atan2(self.e[1].y() - self.e[0].y(), self.e[1].x() - self.e[0].x()))
        return a - 180 if a > 90 else a + 180 if a <= -90 else a

    def movido(self, dx, dy):
        return Cuadrante([QgsPointXY(p.x() + dx, p.y() + dy) for p in self.e], self.crs)

    def girado(self, grados):
        c, a = self.centro(), math.radians(grados)
        s, k = math.sin(a), math.cos(a)
        return Cuadrante([QgsPointXY(c.x() + (p.x() - c.x()) * k - (p.y() - c.y()) * s,
                                     c.y() + (p.x() - c.x()) * s + (p.y() - c.y()) * k) for p in self.e], self.crs)

    def con_esquina(self, i, m):
        """Lleva la esquina i al punto m; la opuesta queda fija y el giro se conserva."""
        o = self.e[(i + 2) % 4]
        nuevas = list(self.e)
        nuevas[i] = o
        for j in ((i + 1) % 4, (i + 3) % 4):
            q = self.e[j]
            largo = o.distance(q)
            ux, uy = (q.x() - o.x()) / largo, (q.y() - o.y()) / largo
            t = max(self.MINIMO, (m.x() - o.x()) * ux + (m.y() - o.y()) * uy)
            nuevas[j] = QgsPointXY(o.x() + ux * t, o.y() + uy * t)
            nuevas[i] = QgsPointXY(nuevas[i].x() + ux * t, nuevas[i].y() + uy * t)
        return Cuadrante(nuevas, self.crs)

    def lados(self):
        """Nombre de cada lado según hacia dónde mira."""
        c = self.centro()
        return [plano.LADOS[nucleo._rumbo(c, QgsPointXY((p.x() + q.x()) / 2, (p.y() + q.y()) / 2))]
                for p, q in zip(self.e, self.e[1:] + self.e[:1])]

    def fondo(self, lado):
        return self.e[(lado + 1) % 4].distance(self.e[(lado + 2) % 4])

    def lineas(self, lado, distancia, invertir=False):
        """Pares de puntos, desde el lado de partida hacia el opuesto. Van de oeste a este (o de norte a sur)."""
        a, b, c = self.e[lado], self.e[(lado + 1) % 4], self.e[(lado + 2) % 4]
        fondo = self.fondo(lado)
        cuantas = int(fondo / distancia + 1e-6) + 1
        if cuantas > MAX_CORTES:
            raise nucleo.ErrorCorte('Con esa distancia saldrían %s cortes. El máximo es %d: aumenta la distancia.' % (n(cuantas), MAX_CORTES))
        vx, vy = (c.x() - b.x()) / fondo, (c.y() - b.y()) / fondo
        dx, dy, largo = b.x() - a.x(), b.y() - a.y(), a.distance(b)
        alreves = dy > 0 if abs(dx) < .02 * largo else dx < 0
        if alreves != invertir:
            a, b = b, a
        return [tuple(QgsPointXY(p.x() + vx * distancia * i, p.y() + vy * distancia * i) for p in (a, b)) for i in range(cuantas)]


class Lineas:
    """Líneas de una capa, en coordenadas UTM. Ocupa el lugar del cuadrante cuando la serie no sale de uno."""
    e = None
    proporcion = 1 / 3         # del marco: lado menor respecto del mayor

    def __init__(self, lineas, crs, letras=None, capa=''):
        self.l, self.crs, self.letras, self.capa = [[QgsPointXY(p) for p in l] for l in lineas], crs, letras, capa

    @classmethod
    def de_entidades(cls, entidades, crs, contexto, capa=''):
        """entidades: [(geometría, rótulo o None)]. Conserva las letras si todas tienen un rótulo propio como A-A'."""
        if not entidades:
            raise nucleo.ErrorCorte('La capa no tiene líneas.')
        if len(entidades) > MAX_CORTES:
            raise nucleo.ErrorCorte('La capa tiene más de %d líneas, que es el máximo. Selecciona las que quieras usar.' % MAX_CORTES)
        utm = nucleo.crs_metrico(entidades[0][0], crs, contexto)
        t, lineas, letras = QgsCoordinateTransform(crs, utm, contexto), [], []
        for g, rotulo in entidades:
            g = una_linea(g)
            g.transform(t)
            lineas.append([QgsPointXY(v) for v in g.vertices()])
            m = re.fullmatch(r"(\w{1,3})-\1'", rotulo or '')
            letras.append(m.group(1) if m else None)
        propias = None not in letras and len({x.upper() for x in letras}) == len(letras)
        return cls(lineas, utm, letras if propias else None, capa)

    def poligono(self):
        """Marco de las líneas, con una proporción mínima entre sus lados."""
        caja = QgsGeometry.fromMultiPolylineXY(self.l).boundingBox()
        minimo = max(caja.width(), caja.height(), 1) * self.proporcion
        caja = QgsRectangle.fromCenterAndSize(caja.center(), max(caja.width(), minimo), max(caja.height(), minimo))
        return QgsGeometry.fromRect(caja)

    def distancia(self):
        """Separación entre las líneas si son paralelas y regulares; si no, None."""
        if len(self.l) < 2 or any(len(l) != 2 for l in self.l):
            return None
        a, b = self.l[0]
        largo = a.distance(b)
        if not largo:
            return None
        nx, ny = -(b.y() - a.y()) / largo, (b.x() - a.x()) / largo
        pos = []
        for l in self.l:
            u, v = ((p.x() - a.x()) * nx + (p.y() - a.y()) * ny for p in l)
            if abs(u - v) > .002 * largo:
                return None
            pos.append((u + v) / 2)
        pasos = [q - p for p, q in zip(pos, pos[1:])]
        medio = sum(pasos) / len(pasos)
        return round(abs(medio), 1) if abs(medio) > .5 and all(abs(p - medio) <= .01 * abs(medio) for p in pasos) else None

    def lineas(self, lado=0, distancia=0, invertir=False):
        return [tuple(l[::-1] if invertir else l) for l in self.l]


def una_linea(g):
    """La geometría como una sola línea continua."""
    g = QgsGeometry(g)
    if g.isMultipart():
        g = g.mergeLines()
        if g.isMultipart() and len(g.asGeometryCollection()) > 1:
            raise nucleo.ErrorCorte('Hay una línea con partes separadas. Usa líneas continuas.')
    return QgsGeometry.fromPolylineXY([QgsPointXY(v) for v in g.vertices()])


def nombres(primera, cuantos):
    """A, B… Z, AA…; o 1, 2, 3 si se empieza con un número."""
    primera = primera.strip().upper() or 'A'
    if primera.isdigit():
        return [str(int(primera) + i) for i in range(cuantos)]
    if not all('A' <= x <= 'Z' for x in primera):
        return ['%s%d' % (primera, i + 1) for i in range(cuantos)]
    v = 0
    for x in primera:
        v = v * 26 + ord(x) - 64
    salida = []
    for i in range(v, v + cuantos):
        s = ''
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        salida.append(s)
    return salida


@dataclass
class Item:
    letra: str                 # vacía si el corte se omite y los demás se renombran
    linea: tuple
    corte: object = None       # None si la línea cae fuera del DEM
    incluido: bool = True

    @property
    def rotulo(self):
        return "%s-%s'" % (self.letra, self.letra) if self.letra else 'omitido'


@dataclass
class Serie:
    items: list
    cuadrante: object          # Cuadrante o Lineas
    distancia: float           # None si las líneas no son regulares
    areas: list                # [(nombre, color, geometría)] recortadas al plano
    curvas: list               # [[(x, y)…]]
    equidistancia: float
    avisos: list

    def __post_init__(self):
        self.originales = [i.letra for i in self.items]

    def incluidos(self):
        return [i for i in self.items if i.corte and i.incluido]

    def nombrar(self, primera, solo_incluidos):
        """Reparte las letras entre los cortes incluidos, o devuelve a cada uno la original."""
        inc = self.incluidos()
        for i, l in zip(self.items, self.originales):
            i.letra = '' if solo_incluidos else l
        if solo_incluidos:
            for i, l in zip(inc, nombres(primera, len(inc))):
                i.letra = l


def _curvas(cuad, lector, a_dem):
    """Curvas de nivel aproximadas para el plano de ubicación."""
    caja = cuad.poligono().boundingBox()
    caja.scale(1.12)
    nx = 70
    paso = caja.width() / nx
    ny = max(2, int(caja.height() / paso))
    if ny > 140:
        ny, paso = 140, caja.height() / 140
        nx = max(2, int(caja.width() / paso))
    ds = gdal.GetDriverByName('MEM').Create('', nx, ny, 1, gdal.GDT_Float64)
    ds.SetGeoTransform((caja.xMinimum(), paso, 0, caja.yMaximum(), 0, -paso))
    b, vacio, zs = ds.GetRasterBand(1), -1e30, []
    b.SetNoDataValue(vacio)
    import struct
    for f in range(ny):
        fila = []
        for c in range(nx):
            w = a_dem.transform(QgsPointXY(caja.xMinimum() + (c + .5) * paso, caja.yMaximum() - (f + .5) * paso))
            z = lector.cota(w.x(), w.y())
            fila.append(vacio if z is None else z)
        zs += [z for z in fila if z != vacio]
        b.WriteRaster(0, f, nx, 1, struct.pack('%dd' % nx, *fila), buf_type=gdal.GDT_Float64)
    if not zs or max(zs) - min(zs) < .01:
        return [], 0
    eq = paso_redondo(max(zs) - min(zs), 14)
    drv = ogr.GetDriverByName('MEM' if int(gdal.VersionInfo()) >= 3110000 else 'Memory')
    mem = drv.CreateDataSource('c')
    capa = mem.CreateLayer('c', None, ogr.wkbLineString)
    capa.CreateField(ogr.FieldDefn('id', ogr.OFTInteger))
    gdal.ContourGenerate(b, eq, 0, [], 1, vacio, capa, 0, -1)
    salida = []
    for f in capa:
        g = f.GetGeometryRef()
        salida.append([(p[0], p[1]) for p in g.GetPoints()])
    return salida, eq


def _niveles_comunes(cortes):
    """Si las capas se superponen en algún corte, cada una se dibuja igual en toda la serie."""
    ordenes = sorted({t.orden for c in cortes for t in c.tramos})
    por_capa = lambda c, o: [t for t in c.tramos if t.orden == o]
    choca = lambda a, b: a.orden != b.orden and a.ini < b.fin - nucleo.TOL and b.ini < a.fin - nucleo.TOL
    if not any(choca(a, b) for c in cortes for a in c.tramos for b in c.tramos):
        return
    base = 0
    for o in ordenes:
        for c in cortes:
            nucleo._niveles([por_capa(c, o)])
        alto = 1 + max(t.nivel for c in cortes for t in por_capa(c, o))
        for c in cortes:
            for t in por_capa(c, o):
                t.nivel += base
        base += alto


def _ubicacion(cuad, lector, dem, contexto, areas):
    """Áreas y curvas de nivel para el plano de ubicación."""
    caja = cuad.poligono().boundingBox()
    caja.scale(1.12)
    marco, zonas = QgsGeometry.fromRect(caja), []
    for cfg in areas:
        for _, g, nombre, color in nucleo._entidades(cfg, marco, cuad.crs, contexto):
            pol = nucleo._como_poligono(g)
            r = pol.intersection(marco) if pol else None
            if r and not r.isEmpty():
                zonas.append((nombre, color, r))
    return (zonas, *_curvas(cuad, lector, QgsCoordinateTransform(cuad.crs, dem.crs(), contexto)))


def de_un_corte(linea, crs, corte, dem, contexto, areas=(), banda=1):
    """Serie de un solo corte ya calculado: reúne lo que necesita su plano de ubicación."""
    l = Lineas.de_entidades([(linea, None)], crs, contexto)
    l.proporcion = 1
    item = Item('A', l.lineas()[0], corte)
    return Serie([item], l, None, *_ubicacion(l, nucleo.Dem(dem, banda), dem, contexto, areas), [])


def calcular(cuad, lado, distancia, dem, contexto, areas=(), referencias=(), banda=1, letra='A', invertir=False):
    pares = cuad.lineas(lado, distancia, invertir)
    if not cuad.e:
        distancia = cuad.distancia()
    lector = nucleo.Dem(dem, banda)
    items = [Item(l, p) for l, p in zip(getattr(cuad, 'letras', None) or nombres(letra, len(pares)), pares)]
    fuera, avisos = 0, []
    for it in items:
        try:
            it.corte = nucleo.calcular(QgsGeometry.fromPolylineXY(list(it.linea)), cuad.crs, dem, contexto, areas, referencias,
                                       banda, cuad.crs, lector, PUNTOS_POR_CORTE)
        except nucleo.ErrorCorte:
            fuera += 1
    cortes = [i.corte for i in items if i.corte]
    if not cortes:
        raise nucleo.ErrorCorte('Los cortes caen fuera del DEM o en una zona sin datos.')
    _niveles_comunes(cortes)
    if fuera:
        avisos.append('Fuera del DEM, sin perfil: %d de %d cortes.' % (fuera, len(items)))
    for c in cortes:
        avisos += [a for a in c.avisos if ('abierta' in a or 'un punto cada' in a) and a not in avisos]
    for cfg in areas:
        if not any(t.capa == cfg['capa'].name() for c in cortes for t in c.tramos):
            avisos.append('Ningún corte cruza un área de «%s».' % cfg['capa'].name())
    if any(p[1] is None for c in cortes for p in c.puntos):
        avisos.append('El DEM no tiene datos en parte de los cortes: el perfil se interrumpe ahí.')
    celda = cortes[0].celda
    if any(t.celdas < nucleo.MIN_CELDAS for c in cortes for t in c.tramos):
        avisos.append('Hay cruces de menos de %d celdas del DEM (%.0f m por celda). Lectura territorial, no apta para diseño.' % (nucleo.MIN_CELDAS, celda))
    if distancia and distancia < celda and len(items) > 1:
        avisos.append('Los cortes están a menos de una celda del DEM (%.0f m): casi no cambian entre sí.' % celda)

    return Serie(items, cuad, distancia, *_ubicacion(cuad, lector, dem, contexto, areas), avisos)


class LaminaSerie(Lamina):
    """Una página de la lámina comparativa. Todas comparten escala, exageración y rango de cotas."""

    def __init__(self, serie, items, plan, pagina, paginas):
        self.s, self.items, self.p = serie, items, plan
        self.pagina, self.paginas = pagina, paginas
        self.ancho, self.alto, self.k = plan.ancho, plan.alto, plan.k
        self.titulo, self.escala, self.exageracion = plan.titulo, plan.den, plan.ev
        self.x_ini, self.mm = plan.x0, 1000 / plan.den
        self.elementos, self.filas = [], []
        self._dibujar()
        from .lamina import ORDEN
        self.elementos.sort(key=lambda e: ORDEN.index(e[1]))

    def leer(self, x, y):
        d = (x - self.x_ini) / self.mm
        for i, (arriba, abajo) in enumerate(self.filas):
            if arriba <= y <= abajo and 0 <= d <= self.items[i].corte.longitud:
                return self.s.items.index(self.items[i]), d, arriba, abajo
        return None

    def _dibujar(self):
        p, k, m = self.p, self.k, self.p.margen
        der = self.ancho - m
        todos = self.s.incluidos()
        hoja = '   ·   Página %d de %d' % (self.pagina, self.paginas) if self.paginas > 1 else ''
        self.texto('Titulos', m, m + 5 * k, recorta(self.titulo, 16 * k, der - m, True), 16, negrita=True)
        self.texto('Titulos', m, m + 10 * k, '%s%s   ·   Escala horizontal 1:%s   ·   Exageración vertical %s×   ·   %s   ·   Misma escala y rango de cotas%s' % (
            '%d cortes' % len(todos) if len(todos) != 1 else '1 corte', ' cada %s m' % format(self.s.distancia, ',g') if self.s.distancia else '', n(p.den), format(p.ev, 'g'), plano.vista([i.linea for i in todos]), hoja), 8.5, GRIS)

        mm, mmz = 1000 / p.den, 1000 / p.den * p.ev
        X = lambda d: p.x0 + d * mm
        if p.tabla:
            for (x, _), h in zip(p.cols, p.cabezas):
                self.texto('Tabla', x, p.y0 - 1.5 * k, h, 7, GRIS, ancla='start' if h == 'Área' else 'end')
        pz = paso_redondo(p.relieve, max(2, p.relieve * mmz / (3.6 * k)))
        base = p.y0
        for it in self.items:
            c = it.corte
            base += p.alto_fila
            Y = lambda z, base=base: base - (z - p.z0) * mmz
            self.filas.append((base - p.alto_fila, base))
            corridas = self._suelo(c, X, Y, base)
            fin = X(c.longitud)
            z = math.ceil(p.z0 / pz) * pz
            while z <= p.zmax:
                self.linea('Ejes', [(p.x0, Y(z)), (fin, Y(z))], SUAVE, .1)
                self.texto('Ejes', p.x0 - 1.5 * k, Y(z) + .9 * k, n(z, 0 if pz >= 1 else 1), 6.5, GRIS, ancla='end')
                z += pz
            self.linea('Ejes', [(p.x0, base), (fin, base)], TINTA, .2)
            self._perfil(c, X, Y, corridas, .8)
            self.texto('Titulos', p.x0 - 10 * k, base - 2 * k - min(7 * k, p.alto_fila * .2), it.rotulo, 11, negrita=True, ancla='end')

            for t in c.tramos:
                a, b = X(t.ini), X(t.fin)
                alturas = [z for z in (t.z_ini, t.z_fin)]
                for x, z in zip((a, b), alturas):
                    arriba = (Y(z) if z is not None else base - 5 * k) - 2.5 * k if t.nivel == 0 else base - 2.5 * k * t.nivel
                    self.linea('Limites', [(x, arriba), (x, base)], t.color, .18 * k, (1.2 * k, .8 * k))
                if p.varias and t.nivel == 0:
                    rot = t.nombre if ancho_texto(t.nombre, 6.5 * k, True) < b - a - 1 else str(t.num)
                    self.texto('Rotulos', (a + b) / 2, base - 1.2 * k - 2.5 * k * max((u.nivel for u in c.tramos), default=0), rot, 6.5,
                               legible(t.color), True, 'middle')
            libre = p.x0
            for q in c.cruces:
                if q.z is None:
                    continue
                x, y = X(q.d), Y(q.z)
                self.linea('Referencias', [(x, y - 3.5 * k), (x, y)], q.color, .25 * k)
                nombre = recorta(q.nombre, 6 * k, 24 * k)
                w = ancho_texto(nombre, 6 * k)
                if x - w / 2 > libre and x + w / 2 < fin + 5 * k:
                    # Por encima del terreno en todo el ancho del rótulo.
                    y = min([y - 3.5 * k] + [Y(q2[1]) for q2 in c.puntos if q2[1] is not None and abs(X(q2[0]) - x) <= w / 2 + 1])
                    self.linea('Referencias', [(x, y), (x, Y(q.z))], q.color, .25 * k)
                    self.texto('Referencias', x, y - .8 * k, nombre, 6, legible(q.color), ancla='middle')
                    libre = x + w / 2 + 1

            if p.tabla:
                caben = max(1, int((p.alto_fila - 2 * k) / (4 * k)))
                ver = c.tramos if len(c.tramos) <= caben else c.tramos[:max(1, caben - 1)]
                y = base - 2 * k - (max(1, len(ver)) - 1 + (len(ver) < len(c.tramos))) * 4 * k
                if not c.tramos:
                    self.texto('Tabla', p.cols[-1][0], y, 'No cruza el área' if p.hay_areas else 'Sin área marcada', 7, GRIS, ancla='end')
                for t in ver:
                    v = [n(t.longitud) + ' m', 's/d' if t.desnivel is None else n(t.desnivel, 0, True) + ' m',
                         's/d' if t.pendiente is None else n(t.pendiente, 1, True) + ' %']
                    if p.varias:
                        v.insert(0, recorta('%d %s' % (t.num, t.nombre), 7 * k, 25 * k))
                    for j, ((x, _), s) in enumerate(zip(p.cols, v)):
                        nombre = p.varias and j == 0
                        self.texto('Tabla', x, y, s, 7 if nombre else 7.5, legible(t.color) if nombre else TINTA, ancla='start' if nombre else 'end')
                    y += 4 * k
                if len(ver) < len(c.tramos):
                    self.texto('Tabla', p.cols[-1][0], y, 'y %d más, en el CSV' % (len(c.tramos) - len(ver)), 6.5, GRIS, ancla='end')

        largo = max(i.corte.longitud for i in self.items)
        pd = paso_redondo(largo, max(2, largo * mm / (16 * k)))
        d = 0
        while d <= largo + 1e-6:
            self.linea('Ejes', [(X(d), base), (X(d), base + 1.2 * k)], TINTA, .15)
            self.texto('Ejes', X(d), base + 4.3 * k, n(d, 0 if pd >= 1 else 1), 7, GRIS, ancla='middle')
            d += pd
        self.texto('Ejes', X(largo / 2), base + 8.4 * k, 'Distancia sobre cada línea de corte (m)', 7.5, GRIS, ancla='middle')
        if p.plano:
            plano.dibujar(self, self.s, self.items, m, p.y0, p.ancho_plano, (self.alto - p.y0) * .5, p.y_fin)
        y = self.alto - m - 4 * k * len(p.lineas_aviso)
        c = self.items[0].corte
        self.texto('Pie', m, y, recorta('Fuente: %s, celda de %s m   ·   Medido en %s   ·   %s%s' % (
            p.fuente, n(c.celda, 0 if c.celda >= 10 else 1), c.crs_nombre, date.today().strftime('%d/%m/%Y'),
            '   ·   La tabla mide solo la parte que cruza el área' if p.tabla and p.hay_areas else ''), 7 * k, der - m), 7, GRIS)
        for i, l in enumerate(p.lineas_aviso, 1):
            self.texto('Pie', m, y + 4 * k * i, l, 7, GRIS)


class _Plan:
    """Medidas comunes a todas las páginas."""


def paginas(serie, tamano='A3', titulo='', escala=None, exageracion=None, fuente='', por_pagina=None, con_plano=True, tabla=True):
    inc = serie.incluidos()
    if not inc:
        return []
    p = _Plan()
    p.ancho, p.alto = TAMANOS[tamano]
    k = p.k = 1.0 if tamano == 'A4' else 1.25
    p.margen = m = 12 * k
    p.titulo = titulo or ('Cortes en serie %s a %s' % (inc[0].rotulo, inc[-1].rotulo) if len(inc) > 1 else 'Corte territorial ' + inc[0].rotulo)
    p.fuente = fuente or 'DEM %s' % inc[0].corte.dem
    p.plano, p.tabla = con_plano, tabla
    tramos = [t for i in inc for t in i.corte.tramos]
    p.hay_areas = bool(tramos) or bool(serie.areas)
    p.varias = len({t.nombre for t in tramos}) > 1
    der = p.ancho - m
    ancho_tabla = (45 + (27 if p.varias else 0)) * k if tabla else 0
    p.cabezas = (['Área'] if p.varias else []) + ['Longitud', 'Desnivel', 'Pendiente']
    p.cols = ([(der - ancho_tabla + 1 * k, 0)] if p.varias else []) + [(der - 30 * k, 0), (der - 15.5 * k, 0), (der, 0)]
    p.ancho_plano = p.ancho * .235 if con_plano else 0
    p.x0 = m + p.ancho_plano + (6 * k if con_plano else 0) + 25 * k
    util = der - ancho_tabla - (4 * k if tabla else 0) - p.x0
    zs = [z for i in inc for z in i.corte.cotas()]
    zmin, p.zmax = min(zs), max(zs)
    p.relieve = relieve = max(p.zmax - zmin, 1)
    largo = max(i.corte.longitud for i in inc)
    niveles = max((t.nivel for t in tramos), default=0)
    zocalo, aire = (2.5 + 2.5 * niveles + (2.5 if p.varias else 0)) * k, (4 + (5 if any(i.corte.cruces for i in inc) else 0)) * k
    p.y0 = m + 19 * k

    avisos = list(serie.avisos)
    partir = lambda: Lamina._partir(p, avisos, 7, der - m)
    p.lineas_aviso = partir()

    def alto_util():
        return p.alto - m - 4 * k * len(p.lineas_aviso) - 14 * k - p.y0
    fila = lambda den, ev: relieve * 1000 / den * ev + zocalo + aire
    minimo = min(por_pagina or 1, len(inc))
    cabe = lambda den, ev: largo * 1000 / den <= util + 1e-6 and fila(den, ev) * minimo <= alto_util() + 1e-6
    den = escala
    if den and not cabe(den, exageracion or 1):
        avisos.append('La escala 1:%s no cabe en la lámina: se usó otra.' % n(den))
        p.lineas_aviso = partir()
        den = None
    ev = exageracion
    if not den:
        den = next((e for e in ESCALAS if cabe(e, ev or 1)), None)
        if not den:
            raise nucleo.ErrorCorte('Los cortes no caben en la lámina con esas opciones. Reduce los cortes por página o la exageración.')
    libre = alto_util()
    filas = minimo if por_pagina else min(len(inc), max(1, int(libre / max(fila(den, ev or 1), 17 * k))))
    alto = libre / filas
    if not ev:
        posibles = [e for e in EXAGERACIONES if fila(den, e) <= alto + 1e-6] or [1]
        ev = next((e for e in posibles if relieve * 1000 / den * e >= .5 * alto), posibles[-1])
    # Sin filas desproporcionadas cuando hay pocos cortes.
    p.alto_fila = min(alto, max(fila(den, ev) * 1.6, 24 * k))
    p.den, p.ev, p.z0 = den, ev, zmin - zocalo / (1000 / den * ev)
    p.y_fin = p.y0 + libre
    grupos = [inc[i:i + filas] for i in range(0, len(inc), filas)]
    return [LaminaSerie(serie, g, p, i, len(grupos)) for i, g in enumerate(grupos, 1)]


def laminas_sueltas(serie, tamano, titulo, escala, exageracion, fuente, con_plano=True):
    """Una lámina por corte con dato, todas con la misma escala y exageración."""
    inc = [i for i in serie.items if i.corte]
    crear = lambda i, e, v: Lamina(i.corte, tamano, '%s · %s' % (titulo, i.rotulo) if titulo else '' if i.letra else 'Corte omitido', i.letra or '–', e, v, fuente,
                                    serie if con_plano else None, i)
    if not escala or not exageracion:
        pruebas = [crear(i, escala, exageracion) for i in inc]
        escala = max(q.escala for q in pruebas)
        pruebas = [crear(i, escala, exageracion) for i in inc]
        exageracion = min(q.exageracion for q in pruebas)
    return [(i, crear(i, escala, exageracion)) for i in inc]
