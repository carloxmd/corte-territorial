"""Plano de ubicación de los cortes y sentido de vista."""
import math

from qgis.core import QgsPointXY

from .lamina import GRIS, TINTA, mezcla, recorta
from .nucleo import _rumbo

AZUL, CLARO = '#0a6cff', '#9dbfe8'
LADOS = {'N': 'Norte', 'NE': 'Noreste', 'E': 'Este', 'SE': 'Sureste', 'S': 'Sur', 'SO': 'Suroeste', 'O': 'Oeste', 'NO': 'Noroeste'}
TRAZO = 1.8        # mm: largo del trazo que señala hacia dónde se mira


def vista(lineas):
    """Hacia dónde se mira, con A a la izquierda y A' a la derecha."""
    rumbos = set()
    for l in lineas:
        a, b = l[0], l[-1]
        general = math.atan2(b.y() - a.y(), b.x() - a.x())
        for p, q in zip(l, l[1:]):
            giro = math.atan2(q.y() - p.y(), q.x() - p.x()) - general
            if p.distance(q) and abs(math.atan2(math.sin(giro), math.cos(giro))) > math.radians(22.5):
                return 'Vista variable'
        rumbos.add(_rumbo(QgsPointXY(0, 0), QgsPointXY(a.y() - b.y(), b.x() - a.x())))
    return 'Vista hacia el ' + LADOS[rumbos.pop()].lower() if len(rumbos) == 1 else 'Vista variable'


def extremos(pts):
    """[(punto, dirección hacia afuera, dirección de la vista)] en A y en A', con el eje Y hacia abajo."""
    pts = [p for i, p in enumerate(pts) if not i or math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) > 1e-9]
    salida = []
    for q, (a, b), s in ((pts[0], pts[:2], -1), (pts[-1], pts[-2:], 1)) if len(pts) > 1 else ():
        largo = math.hypot(b[0] - a[0], b[1] - a[1])
        ux, uy = (b[0] - a[0]) / largo, (b[1] - a[1]) / largo
        salida.append((q, (ux * s, uy * s), (uy, -ux)))
    return salida


def dibujar(lam, s, items, x0, arriba, ancho, alto, fin):
    """Plano y leyenda en una columna de la lámina. Los cortes de items se resaltan; los demás quedan claros."""
    k = lam.k
    caja = s.cuadrante.poligono().boundingBox()
    caja.scale(1.12)
    y0 = arriba + 8 * k
    e = min((ancho - 5 * k) / caja.width(), alto / caja.height())
    dx = (ancho - caja.width() * e) / 2
    M = lambda x, y: (x0 + dx + (x - caja.xMinimum()) * e, y0 + (caja.yMaximum() - y) * e)
    lam.texto('Titulos', x0, arriba + 3 * k, 'Ubicación de los cortes' if len(items) > 1 else 'Ubicación del corte', 9, negrita=True)
    for c in s.curvas:
        if len(c) > 1:
            lam.linea('Plano', [M(*q) for q in c], '#c4bfb3', .1)
    for _, color, g in s.areas:
        for parte in g.asGeometryCollection() if g.isMultipart() else [g]:
            if parte.asPolygon():
                aros = [[M(q.x(), q.y()) for q in aro] for aro in parte.asPolygon()]
                lam.area('Plano', aros[0], mezcla(color, .35, '#ffffff'))
                for aro in aros[1:]:
                    lam.area('Plano', aro, '#ffffff')
                for aro in aros:
                    lam.linea('Plano', aro, color, .3 * k)
    if s.cuadrante.e:
        esq = [M(q.x(), q.y()) for q in s.cuadrante.e]
        lam.linea('Plano', esq + esq[:1], TINTA, .25 * k)

    ver = [(it, it in items, [M(q.x(), q.y()) for q in it.linea]) for it in s.items if it.corte and (it.incluido or it in items)]
    ver.sort(key=lambda v: v[1])        # los resaltados, encima
    orden = sorted(ver, key=lambda v: s.items.index(v[0]))
    juntas = [math.hypot(a[2][i][0] - b[2][i][0], a[2][i][1] - b[2][i][1]) for a, b in zip(orden, orden[1:]) for i in (0, -1)]
    paso = min(juntas, default=1e9)
    # Si las líneas están muy juntas, solo se rotulan algunas; las resaltadas tienen prioridad.
    con_letra, puestas = set(), []
    for it, aqui, pts in sorted(orden, key=lambda v: not v[1]):
        if it.letra and all(math.hypot(pts[0][0] - q[0], pts[0][1] - q[1]) >= 3 * k for q in puestas):
            puestas.append(pts[0])
            con_letra.add(id(it))
    for it, aqui, pts in ver:
        color, g = AZUL if aqui else CLARO, (.35 if aqui else .2) * k
        lam.linea('Plano', pts, color, g)
        largo = min(TRAZO * k, .3 * paso)
        if largo < .7 * k:
            largo = TRAZO * k if id(it) in con_letra else 0
        for (q, u, v), t in zip(extremos(pts), (it.letra, it.letra + "'")):
            if largo:
                o = (q[0] + u[0] * 1.2 * k, q[1] + u[1] * 1.2 * k)
                lam.linea('Plano', [q, o, (o[0] + v[0] * largo, o[1] + v[1] * largo)], color, g)
            if id(it) in con_letra:
                lam.texto('Rotulos', q[0] + u[0] * 3.9 * k, q[1] + u[1] * 3.9 * k + .9 * k, t, 6.5, TINTA if aqui else GRIS, True, 'middle')

    # Norte y leyenda
    nx, ny = x0 + ancho - 2 * k, arriba + 3.5 * k
    lam.area('Plano', [(nx, ny - 4.5 * k), (nx + 1.3 * k, ny), (nx, ny - 1 * k), (nx - 1.3 * k, ny)], TINTA)
    lam.texto('Rotulos', nx - 2 * k, ny, 'N', 8, negrita=True, ancla='end')
    y = y0 + caja.height() * e + 8 * k
    vistos = []
    for nombre, color, _ in s.areas:
        if (nombre, color) not in vistos:
            vistos.append((nombre, color))
    for i, (nombre, color) in enumerate(vistos):
        if y > fin - 14 * k:
            lam.texto('Rotulos', x0 + 7 * k, y, 'y %d áreas más' % (len(vistos) - i), 7, GRIS)
            y += 5 * k
            break
        marco = [(x0, y - 2.6 * k), (x0 + 5 * k, y - 2.6 * k), (x0 + 5 * k, y), (x0, y)]
        lam.area('Plano', marco, mezcla(color, .35, '#ffffff'))
        lam.linea('Plano', marco + marco[:1], color, .3 * k)
        lam.texto('Rotulos', x0 + 7 * k, y - .2 * k, recorta(nombre, 7.5 * k, ancho - 8 * k), 7.5)
        y += 5 * k
    leyenda = [('Línea de corte y sentido de vista', AZUL, .35)] + ([('Cuadrante', TINTA, .25)] if s.cuadrante.e else [])
    if s.equidistancia:
        leyenda.append(('Curvas de nivel cada %s m, aproximadas' % format(s.equidistancia, 'g'), '#c4bfb3', .25))
    for t, color, g in leyenda:
        if y <= fin:
            lam.linea('Plano', [(x0, y - 1.2 * k), (x0 + 5 * k, y - 1.2 * k)], color, g * k)
            lam.texto('Rotulos', x0 + 7 * k, y - .2 * k, recorta(t, 7.5 * k, ancho - 8 * k), 7.5)
        y += 5 * k
