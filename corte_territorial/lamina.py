"""Compone la lámina una sola vez, como lista de elementos en milímetros.

La vista previa, el PNG, el PDF y el SVG dibujan esa misma lista, así que coinciden.
"""
import math
from datetime import date
from html import escape

from qgis.PyQt.QtCore import QMarginsF, QPointF, Qt
from qgis.PyQt.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QImage, QPageLayout, QPageSize,
    QPainter, QPdfWriter, QPen, QPolygonF)

from qgis.core import QgsPointXY

FUENTE = 'Arial'
TINTA, GRIS, SUAVE = '#222222', '#666666', '#cfcfcf'
SUELO = '#e6e3dc'
TAMANOS = {'A4': (297, 210), 'A3': (420, 297)}
ESCALAS = [100, 200, 250, 500, 750, 1000, 1250, 1500, 2000, 2500, 3000, 4000, 5000, 7500]
ESCALAS += [e * k for k in (10, 100) for e in (1000, 1250, 1500, 2000, 2500, 3000, 4000, 5000, 7500)] + [1000000]
EXAGERACIONES = [1, 1.5, 2, 2.5, 3, 4, 5, 7.5, 10, 15, 20]
ORDEN = ('Plano', 'Terreno', 'Areas', 'Ejes', 'Perfil', 'Limites', 'Referencias', 'Rotulos', 'Titulos', 'Tabla', 'Pie')
PT = 72 / 25.4        # puntos por milímetro


def n(v, dec=0, signo=False):
    if v is None:
        return 's/d'
    v = round(v, dec) + 0.0
    return format(v, ('+' if signo and v else '') + ',.%df' % dec)


def mezcla(color, parte, fondo=SUELO):
    """Color sólido equivalente a una transparencia: más fácil de editar e imprimir."""
    a, b = QColor(color), QColor(fondo)
    f = lambda x, y: round(x * parte + y * (1 - parte))
    return QColor(f(a.red(), b.red()), f(a.green(), b.green()), f(a.blue(), b.blue())).name()


def legible(color):
    """Oscurece un color claro para usarlo en textos sobre blanco."""
    c = QColor(color)
    while .299 * c.red() + .587 * c.green() + .114 * c.blue() > 125:
        c = c.darker(112)
    return c.name()


def ancho_texto(texto, pt, negrita=False):
    f = QFont(FUENTE)
    f.setPixelSize(1000)
    f.setBold(negrita)
    return QFontMetricsF(f).horizontalAdvance(texto) / 1000 * pt / PT


def recorta(texto, pt, ancho, negrita=False):
    if ancho_texto(texto, pt, negrita) <= ancho:
        return texto
    while texto and ancho_texto(texto + '…', pt, negrita) > ancho:
        texto = texto[:-1]
    return texto.rstrip() + '…'


def paso_redondo(rango, maximo):
    crudo = max(rango / maximo, 1e-6)
    base = 10 ** math.floor(math.log10(crudo))
    return next(base * k for k in (1, 2, 5, 10) if base * k >= crudo * .999)


class Lamina:
    """Elementos: ('linea'|'area'|'texto', grupo, datos…)."""

    def __init__(self, corte, tamano='A4', titulo='', letra='A', escala=None, exageracion=None, fuente='', ubicacion=None, item=None):
        # ubicacion: Serie con los datos del plano, o None para no dibujarlo. item: el corte que se resalta.
        self.c, self.ubicacion, self.item = corte, ubicacion, item
        self.ancho, self.alto = TAMANOS[tamano]
        self.k = 1.0 if tamano == 'A4' else 1.25
        self.titulo = titulo or "Corte territorial %s-%s'" % (letra, letra)
        self.letra = letra
        self.fuente = fuente or 'DEM %s' % corte.dem
        self.avisos = list(corte.avisos)
        self.elementos = []
        self._componer(escala, exageracion)
        self.elementos.sort(key=lambda e: ORDEN.index(e[1]))   # mismo apilado en todas las salidas

    # Primitivas -----------------------------------------------------------
    def linea(self, grupo, pts, color=TINTA, grosor=.2, trazo=None):
        self.elementos.append(('linea', grupo, pts, color, grosor, trazo))

    def area(self, grupo, pts, color):
        self.elementos.append(('area', grupo, pts, color))

    def texto(self, grupo, x, y, texto, pt=8, color=TINTA, negrita=False, ancla='start', giro=0):
        self.elementos.append(('texto', grupo, x, y, texto, pt * self.k, color, negrita, ancla, giro))

    # Composición ----------------------------------------------------------
    def _componer(self, escala, exageracion):
        from . import plano        # plano usa las funciones de este módulo
        c, k = self.c, self.k
        margen = 12 * k
        ancho_plano = self.ancho * .235 if self.ubicacion else 0
        izq, der = margen + 12 * k + (ancho_plano + 8 * k if ancho_plano else 0), self.ancho - margen
        util = der - izq
        zs = c.cotas()
        zmin, zmax = min(zs), max(zs)
        relieve = max(zmax - zmin, 1)

        # Tabla y pie, de abajo hacia arriba.
        fila = 5.2 * k
        max_filas = 6 if self.ancho < 400 else 10
        filas = c.tramos if len(c.tramos) <= max_filas else c.tramos[:max_filas - 1]
        sobran = len(c.tramos) - len(filas)
        lineas_aviso = self._partir(self.avisos, 7, der - margen)
        y_pie = self.alto - margen - 4 * k * len(lineas_aviso)
        alto_tabla = fila * (len(filas) + 1 + bool(sobran)) if c.tramos else 0
        y_tabla = y_pie - 8 * k - alto_tabla

        # Franja superior: título, cruces y cotas horizontales de los tramos.
        niveles = 1 + max((t.nivel for t in c.tramos), default=-1)
        largo_ref = min(34 * k, max((ancho_texto(q.nombre, 7 * k) for q in c.cruces), default=0))
        y_letras = margen + 17 * k
        y_niveles = y_letras + 4 * k + (largo_ref + 4 * k if c.cruces else 0)
        techo = y_niveles + niveles * 9 * k
        piso = y_tabla - 14 * k
        libre = piso - techo - 5 * k          # aire sobre la cima
        franja = 2.5 * k * max(0, niveles - 1)
        zocalo = 6 * k + franja               # suelo dibujado bajo la cota mínima

        # Escala horizontal y exageración vertical.
        def cabe(den, ev):
            return c.longitud * 1000 / den <= util + 1e-6 and relieve * 1000 / den * ev + zocalo <= libre + 1e-6
        den = escala
        if den and not cabe(den, exageracion or 1):
            self.avisos.append('La escala 1:%s no cabe en la lámina: se usó otra.' % n(den))
            den = None
        ev = exageracion
        if not den:
            den = next((e for e in ESCALAS if cabe(e, ev or 1)), None)
            if not den:
                den = 10 ** math.ceil(math.log10(max(c.longitud * 1000 / util, relieve * 1000 * (ev or 1) / max(libre - zocalo, 1))))
        if not ev:
            # La menor exageración con la que el relieve ocupa la mitad del alto disponible.
            posibles = [e for e in EXAGERACIONES if cabe(den, e)] or [1]
            ev = next((e for e in posibles if relieve * 1000 / den * e >= .5 * libre), posibles[-1])
        self.escala, self.exageracion = den, ev
        if len(self.avisos) != len(c.avisos):
            lineas_aviso = self._partir(self.avisos, 7, der - margen)
        mm, mmz = 1000 / den, 1000 / den * ev
        # Si el relieve ocupa poco alto, el dibujo se centra en el espacio disponible.
        alto_dib = zocalo + relieve * mmz
        base = piso - max(0, (libre - alto_dib) / 2)
        cima = base - alto_dib
        y_niveles = cima - 5 * k - niveles * 9 * k
        z0 = zmin - zocalo / mmz
        X = lambda d: izq + d * mm
        Y = lambda z: base - (z - z0) * mmz
        fin = X(c.longitud)
        self.x_ini, self.mm = izq, mm
        self.y_techo, self.y_base = y_niveles, base

        # Encabezado
        self.texto('Titulos', margen, margen + 5 * k, recorta(self.titulo, 16 * k, der - margen, True), 16, negrita=True)
        self.texto('Titulos', margen, margen + 10 * k, 'Escala horizontal 1:%s   ·   Exageración vertical %s×   ·   Longitud %s m   ·   %s'
                   % (n(den), format(ev, 'g'), n(c.longitud), plano.vista([[QgsPointXY(x, y) for _, _, x, y in c.puntos]])), 8.5, GRIS)
        if self.ubicacion:
            arriba, abajo = margen + 19 * k, y_tabla - 6 * k
            plano.dibujar(self, self.ubicacion, [self.item or self.ubicacion.items[0]], margen, arriba, ancho_plano,
                          min(ancho_plano, (abajo - arriba) * .6), abajo)

        corridas = self._suelo(c, X, Y, base)

        # Cuadrícula y ejes
        pz = paso_redondo((base - cima) / mmz, max(2, (base - cima) / (9 * k)))
        z = math.ceil(z0 / pz) * pz
        while z <= zmax + 4 * k / mmz:
            self.linea('Ejes', [(izq, Y(z)), (fin, Y(z))], SUAVE, .1)
            self.texto('Ejes', izq - 2 * k, Y(z) + 1 * k, n(z, 0 if pz >= 1 else 1), 7, GRIS, ancla='end')
            z += pz
        self.linea('Ejes', [(izq, cima - 3 * k), (izq, base), (fin, base)], TINTA, .2)
        pd = paso_redondo(c.longitud, max(2, (fin - izq) / (16 * k)))
        d = 0
        while d <= c.longitud + 1e-6:
            self.linea('Ejes', [(X(d), base), (X(d), base + 1.2 * k)], TINTA, .15)
            self.texto('Ejes', X(d), base + 4.3 * k, n(d, 0 if pd >= 1 else 1), 7, GRIS, ancla='middle')
            d += pd
        self.texto('Ejes', (izq + fin) / 2, base + 8.6 * k, 'Distancia sobre la línea de corte (m)', 7.5, GRIS, ancla='middle')
        self.texto('Ejes', izq - 10 * k, (base + cima) / 2, 'Cota (m s. n. m.)', 7.5, GRIS, ancla='middle', giro=-90)

        # Perfil y tramos
        self._perfil(c, X, Y, corridas)
        limites = set()
        for t in c.tramos:
            y = y_niveles + (niveles - 1 - t.nivel) * 9 * k + 6 * k
            for d in (t.ini, t.fin):
                clave = (round(d, 2), t.color)
                if clave not in limites:
                    limites.add(clave)
                    self.linea('Limites', [(X(d), y - 1.5 * k), (X(d), base)], t.color, .2 * k, (1.4 * k, .9 * k))
            a, b = X(t.ini), X(t.fin)
            self.linea('Limites', [(a, y), (b, y)], t.color, .25 * k)
            if b - a > 6 * k:
                for x, s in ((a, 1), (b, -1)):
                    self.area('Limites', [(x, y), (x + s * 1.8 * k, y - .6 * k), (x + s * 1.8 * k, y + .6 * k)], t.color)
            etiqueta = '%s · %s m' % (t.nombre, n(t.longitud))
            if ancho_texto(etiqueta, 8 * k, True) > b - a - 1:
                etiqueta = t.nombre if ancho_texto(t.nombre, 8 * k, True) <= b - a - 1 else str(t.num)
            if ancho_texto(etiqueta, 8 * k, True) <= max(b - a, 2 * k):
                w = ancho_texto(etiqueta, 8 * k, True) / 2 + .6 * k
                m = (a + b) / 2
                # Fondo blanco: el rótulo se lee aunque lo cruce un límite o una referencia.
                self.area('Rotulos', [(m - w, y - .8 * k), (m + w, y - .8 * k), (m + w, y - 4.4 * k), (m - w, y - 4.4 * k)], '#ffffff')
                self.texto('Rotulos', m, y - 1.6 * k, etiqueta, 8, legible(t.color), True, 'middle')
            if t.nivel == 0 and b - a > 34 * k:
                for d, z, ancla, s in ((t.ini, t.z_ini, 'start', 1), (t.fin, t.z_fin, 'end', -1)):
                    if z is not None:
                        # Bajo el perfil, dentro del tramo: siempre queda sobre el suelo.
                        cerca = [p[1] for p in c.puntos if p[1] is not None and abs(p[0] - d) * mm < 20 * k and t.ini <= p[0] <= t.fin]
                        yy = min(Y(min(cerca)) + 4.2 * k, base - franja - 1.2 * k)
                        self.texto('Rotulos', X(d) + s * 1.5 * k, yy, n(z) + ' m', 7, TINTA, ancla=ancla)

        alta = max((p for p in c.puntos if p[1] is not None), key=lambda p: p[1])
        rotulo = 'Cota máx. %s m' % n(alta[1])
        w = ancho_texto(rotulo, 7 * k) / 2
        m, y = min(max(X(alta[0]), izq + w + 1 * k), max(fin - w, izq + w + 1 * k)), Y(alta[1]) - 1.8 * k
        self.area('Rotulos', [(m - w - .5 * k, y + .7 * k), (m + w + .5 * k, y + .7 * k), (m + w + .5 * k, y - 2.3 * k), (m - w - .5 * k, y - 2.3 * k)], '#ffffff')
        self.texto('Rotulos', m, y, rotulo, 7, ancla='middle')

        # Cruces con vías, ríos o límites
        if c.cruces:
            alto = 3.2 * k
            xs = []
            for q in c.cruces:
                xs.append(max(X(q.d), xs[-1] + alto if xs else izq))
            exceso = xs[-1] - (der - 1)
            i = len(xs) - 1
            while exceso > 0 and i >= 0:
                tope = der - 1 - alto * (len(xs) - 1 - i)
                if xs[i] <= tope:
                    break
                xs[i] = tope
                i -= 1
            # Los rótulos bajan con el dibujo cuando este se centra.
            y_ref = y_niveles - 1 * k
            for q, x in zip(c.cruces, xs):
                hasta = Y(q.z) if q.z is not None else base
                self.linea('Referencias', [(x, y_ref - 2.5 * k), (X(q.d), y_ref), (X(q.d), hasta)], q.color, .2 * k)
                self.texto('Referencias', x + 1 * k, y_ref - 3.3 * k, recorta(q.nombre, 7 * k, 34 * k), 7, legible(q.color), giro=-90)
        y_letras = y_niveles - (largo_ref + 6 * k if c.cruces else 1 * k)
        for x, l, r, ancla in ((izq, self.letra, c.rumbos[0], 'start'), (fin, self.letra + "'", c.rumbos[1], 'end')):
            self.texto('Titulos', x, y_letras, l + (' (%s)' % r if r else ''), 12, negrita=True, ancla=ancla)

        # Tabla de tramos
        if c.tramos:
            cols = [('N.º', 0), ('Área cruzada', .05), ('Progresiva (m)', .36), ('Longitud (m)', .5), ('Cota mín. / máx. (m)', .62),
                    ('Desnivel (m)', .78), ('Pendiente media', .89)]
            w = der - margen
            for h, x in cols:
                self.texto('Tabla', margen + x * w, y_tabla, h, 7, GRIS)
            self.linea('Tabla', [(margen, y_tabla + 1.6 * k), (der, y_tabla + 1.6 * k)], GRIS, .15)
            for i, t in enumerate(filas, 1):
                y = y_tabla + i * fila
                valores = [str(t.num), recorta(t.nombre, 8 * k, .29 * w, True), '%s – %s' % (n(t.ini), n(t.fin)), n(t.longitud),
                           '%s / %s' % (n(t.z_min), n(t.z_max)), n(t.desnivel, 0, True),
                           's/d' if t.pendiente is None else n(t.pendiente, 1, True) + ' %']
                for j, (v, (_, x)) in enumerate(zip(valores, cols)):
                    self.texto('Tabla', margen + x * w, y, v, 8, legible(t.color) if j < 2 else TINTA, j < 2)
            if sobran:
                self.texto('Tabla', margen, y_tabla + (len(filas) + 1) * fila, 'y %d cruces más, en la tabla CSV' % sobran, 7, GRIS)

        # Pie
        y = self.alto - margen - 4 * k * len(lineas_aviso)
        self.texto('Pie', margen, y, recorta('Fuente: %s, celda de %s m   ·   Medido en %s   ·   %s' % (
            self.fuente, n(c.celda, 0 if c.celda >= 10 else 1), c.crs_nombre, date.today().strftime('%d/%m/%Y')), 7 * k, der - margen), 7, GRIS)
        for i, l in enumerate(lineas_aviso, 1):
            self.texto('Pie', margen, y + 4 * k * i, l, 7, GRIS)

    def _suelo(self, c, X, Y, base):
        """Suelo, áreas marcadas y franjas. Devuelve los trozos continuos del perfil con dato."""
        k = self.k
        corridas, actual = [], []
        for p in c.puntos:
            if p[1] is None:
                if len(actual) > 1:
                    corridas.append(actual)
                actual = []
            else:
                actual.append(p)
        if len(actual) > 1:
            corridas.append(actual)
        for r in corridas:
            self.area('Terreno', [(X(r[0][0]), base)] + [(X(p[0]), Y(p[1])) for p in r] + [(X(r[-1][0]), base)], SUELO)
        for t in c.tramos:
            for r in corridas:
                s = [p for p in r if t.ini <= p[0] <= t.fin]
                if len(s) > 1 and t.nivel == 0:
                    self.area('Areas', [(X(s[0][0]), base)] + [(X(p[0]), Y(p[1])) for p in s] + [(X(s[-1][0]), base)], mezcla(t.color, .35))
        for t in c.tramos:
            if t.nivel:
                y = base - 2.5 * k * (t.nivel - 1)
                self.area('Areas', [(X(t.ini), y), (X(t.fin), y), (X(t.fin), y - 2.5 * k), (X(t.ini), y - 2.5 * k)], mezcla(t.color, .75))
        return corridas

    def _perfil(self, c, X, Y, corridas, grosor=1):
        """Línea del terreno, con los tramos del primer nivel resaltados."""
        for r in corridas:
            self.linea('Perfil', [(X(p[0]), Y(p[1])) for p in r], TINTA, .35 * self.k * grosor)
        for t in c.tramos:
            for r in corridas if t.nivel == 0 else ():
                s = [p for p in r if t.ini <= p[0] <= t.fin]
                if len(s) > 1:
                    self.linea('Perfil', [(X(p[0]), Y(p[1])) for p in s], t.color, .8 * self.k * grosor)

    def _partir(self, avisos, pt, ancho):
        salida = []
        for a in avisos:
            linea = 'Aviso:'
            for palabra in a.split():
                if ancho_texto(linea + ' ' + palabra, pt * self.k) > ancho:
                    salida.append(linea)
                    linea = '  '
                linea += ' ' + palabra
            salida.append(linea)
        return salida

    def leer(self, x, y):
        """Corte y distancia bajo un punto de la lámina, con el alto del dibujo; None si cae fuera."""
        d = (x - self.x_ini) / self.mm
        return (0, d, self.y_techo, self.y_base) if 0 <= d <= self.c.longitud else None

    def x_de(self, d):
        return self.x_ini + d * self.mm

    # Salidas --------------------------------------------------------------
    def pintar(self, p):
        """Dibuja con un QPainter cuya unidad ya es el milímetro."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for e in self.elementos:
            if e[0] == 'texto':
                _, _, x, y, texto, pt, color, negrita, ancla, giro = e
                f = QFont(FUENTE)
                f.setPixelSize(max(1, round(pt / PT * 100)))
                f.setBold(negrita)
                w = QFontMetricsF(f).horizontalAdvance(texto)
                p.save()
                p.translate(x, y)
                p.rotate(giro)
                p.scale(.01, .01)
                p.setFont(f)
                p.setPen(QColor(color))
                p.drawText(QPointF({'start': 0, 'middle': -w / 2, 'end': -w}[ancla], 0), texto)
                p.restore()
                continue
            forma = QPolygonF([QPointF(*q) for q in e[2]])
            if e[0] == 'area':
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(QColor(e[3])))
                p.drawPolygon(forma)
            else:
                pen = QPen(QColor(e[3]), e[4])
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                if e[5]:
                    pen.setDashPattern([v / e[4] for v in e[5]])
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPolyline(forma)

    def png(self, ruta, dpi=300):
        s = dpi / 25.4
        img = QImage(round(self.ancho * s), round(self.alto * s), QImage.Format.Format_RGB32)
        img.setDotsPerMeterX(round(s * 1000))
        img.setDotsPerMeterY(round(s * 1000))
        img.fill(QColor('white'))
        p = QPainter(img)
        p.scale(s, s)
        self.pintar(p)
        p.end()
        if not img.save(ruta):
            raise OSError('No se pudo guardar ' + ruta)

    def pdf(self, ruta):
        pdf([self], ruta)

    def svg(self, ruta):
        """SVG en puntos (la unidad de Illustrator), con un grupo por tipo de elemento y textos vivos."""
        q = lambda v: ('%.3f' % (v * PT)).rstrip('0').rstrip('.')
        grupos = {}
        for e in self.elementos:
            g = grupos.setdefault(e[1], [])
            if e[0] == 'texto':
                _, _, x, y, texto, pt, color, negrita, ancla, giro = e
                g.append('<text x="%s" y="%s" font-family="%s" font-size="%.2f"%s fill="%s"%s%s>%s</text>' % (
                    q(x), q(y), FUENTE, pt, ' font-weight="bold"' if negrita else '', color,
                    '' if ancla == 'start' else ' text-anchor="%s"' % ancla,
                    ' transform="rotate(%g %s %s)"' % (giro, q(x), q(y)) if giro else '', escape(texto)))
                continue
            pts = ' '.join('%s,%s' % (q(a), q(b)) for a, b in e[2])
            if e[0] == 'area':
                g.append('<polygon points="%s" fill="%s"/>' % (pts, e[3]))
            else:
                trazo = ' stroke-dasharray="%s"' % ' '.join(q(v) for v in e[5]) if e[5] else ''
                g.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linejoin="round"%s/>' % (pts, e[3], q(e[4]), trazo))
        w, h = q(self.ancho), q(self.alto)
        with open(ruta, 'w', encoding='utf-8') as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="%spt" height="%spt" viewBox="0 0 %s %s">\n<title>%s</title>\n'
                    % (w, h, w, h, escape(self.titulo)))
            for orden in ORDEN:
                if orden in grupos:
                    f.write('<g id="%s">\n%s\n</g>\n' % (orden, '\n'.join(grupos[orden])))
            f.write('</svg>\n')


def pdf(laminas, ruta):
    """Una página por lámina."""
    w = QPdfWriter(ruta)
    w.setResolution(1200)
    w.setTitle(laminas[0].titulo)
    w.setCreator('Corte Territorial')
    nombre = QPageSize.PageSizeId.A4 if laminas[0].ancho < 400 else QPageSize.PageSizeId.A3
    w.setPageLayout(QPageLayout(QPageSize(nombre), QPageLayout.Orientation.Landscape, QMarginsF(0, 0, 0, 0)))
    p = QPainter()
    if not p.begin(w):
        raise OSError('No se pudo guardar ' + ruta)
    for i, lam in enumerate(laminas):
        if i:
            w.newPage()
        p.save()
        p.scale(1200 / 25.4, 1200 / 25.4)
        lam.pintar(p)
        p.restore()
    p.end()
