"""Herramientas del mapa: dibujar la línea, y dibujar, mover y girar el cuadrante."""
import math

from qgis.PyQt.QtCore import QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF
from qgis.core import QgsCoordinateTransform, QgsGeometry, QgsProject, QgsWkbTypes
from qgis.gui import QgsMapCanvasItem, QgsMapTool

from . import plano
from .nucleo import ErrorCorte, crs_metrico
from .serie import Cuadrante

LINEA = QgsWkbTypes.GeometryType.LineGeometry
AZUL, AMARILLO = QColor('#0a6cff'), QColor('#ffd400')


class DibujarLinea(QgsMapTool):
    """Clic para agregar vértices, clic derecho para terminar, Esc para cancelar."""
    terminada = pyqtSignal(QgsGeometry)

    def __init__(self, canvas, banda):
        super().__init__(canvas)
        self.banda, self.pts = banda, []
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _ver(self, extra=None):
        pts = self.pts + ([extra] if extra else [])
        self.banda.reset(LINEA)
        for p in pts:
            self.banda.addPoint(p)

    def canvasReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self._cerrar()
            return
        p = self.toMapCoordinates(e.pos())
        if not self.pts or p.distance(self.pts[-1]) > 0:
            self.pts.append(p)
        self._ver()

    def canvasMoveEvent(self, e):
        if self.pts:
            self._ver(self.toMapCoordinates(e.pos()))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.pts = []
            self._ver()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._cerrar()

    def _cerrar(self):
        if len(self.pts) > 1:
            g = QgsGeometry.fromPolylineXY(self.pts)
            self.pts = []
            self.terminada.emit(g)

    def deactivate(self):
        self.pts = []
        super().deactivate()


class DibujoSerie(QgsMapCanvasItem):
    """Cuadrante, líneas con sus letras y tiradores, pintados sobre el mapa."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.cuad, self.lineas, self.letras, self.grises = None, [], [], set()
        self.resaltada, self.tiradores, self.trazo = None, False, []
        self.setZValue(50)

    def boundingRect(self):
        return QRectF(self.canvas.rect())

    def updatePosition(self):
        self.prepareGeometryChange()
        self.update()

    def a_pixel(self, p):
        """Punto del cuadrante (UTM) en píxeles del mapa."""
        t = QgsCoordinateTransform(self.cuad.crs, self.canvas.mapSettings().destinationCrs(), QgsProject.instance())
        return self.toCanvasCoordinates(t.transform(p))

    def esquinas(self):
        return [self.a_pixel(p) for p in self.cuad.e]

    def tirador_giro(self):
        """A 28 píxeles hacia afuera del centro del primer lado."""
        e = self.esquinas()
        m = (e[0] + e[1]) / 2
        c = (e[0] + e[2]) / 2
        d = m - c
        largo = math.hypot(d.x(), d.y()) or 1
        return m, m + d * (28 / largo)

    @staticmethod
    def _sentido(p, extremos, largo):
        """Trazo corto en cada extremo, hacia donde se mira."""
        for q, u, v in extremos:
            o = QPointF(q[0] + u[0] * 5, q[1] + u[1] * 5)
            p.drawPolyline(QPolygonF([QPointF(*q), o, QPointF(o.x() + v[0] * largo, o.y() + v[1] * largo)]))

    def paint(self, p, *_):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.trazo:
            pts = QPolygonF([self.toCanvasCoordinates(q) for q in self.trazo])
            p.setPen(QPen(AZUL, 2))
            p.drawPolyline(pts)
        if not self.cuad:
            return
        esq = self.esquinas() if self.cuad.e else []
        p.setBrush(Qt.BrushStyle.NoBrush)
        for color, g in ((QColor('white'), 4), (QColor('#0a4fbf'), 2)):
            p.setPen(QPen(color, g))
            if esq:
                p.drawPolygon(QPolygonF(esq))
        f = QFont()
        f.setBold(True)
        f.setPixelSize(12)
        p.setFont(f)
        medida = QFontMetricsF(f)
        previo = None
        orden = [[self.a_pixel(q) for q in l] for l in self.lineas]
        paso = min((math.hypot(a[0].x() - b[0].x(), a[0].y() - b[0].y()) for a, b in zip(orden, orden[1:])), default=99)
        for i in sorted(range(len(self.lineas)), key=lambda i: i == self.resaltada):
            pts = orden[i]
            a, ext = pts[0], plano.extremos([(q.x(), q.y()) for q in pts])
            activa = i == self.resaltada
            p.setPen(QPen(AMARILLO if activa else QColor('#b5b5b5') if i in self.grises else AZUL, 4 if activa else 1.6))
            p.drawPolyline(QPolygonF(pts))
            if i not in self.grises and (activa or paso >= 9):
                self._sentido(p, ext, 9 if activa else min(9, paso * .6))
            if not self.letras[i]:
                continue
            # Si las líneas están muy juntas, solo se rotulan algunas.
            if not activa and previo is not None and math.hypot(a.x() - previo.x(), a.y() - previo.y()) < 17:
                continue
            if not activa:
                previo = a
            if not activa and paso < 9 and i not in self.grises:
                self._sentido(p, ext, 9)
            for (q, u, _), texto in zip(ext, (self.letras[i], self.letras[i] + "'")):
                w = medida.horizontalAdvance(texto) + 8
                c = QPointF(q[0] + u[0] * (9 + w / 2), q[1] + u[1] * (9 + w / 2))
                r = QRectF(c.x() - w / 2, c.y() - 8, w, 16)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(AMARILLO if activa else QColor('white')))
                p.drawRoundedRect(r, 3, 3)
                p.setPen(QColor('#222222'))
                p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), texto)
                p.setBrush(Qt.BrushStyle.NoBrush)
        if self.tiradores and esq:
            m, g = self.tirador_giro()
            p.setPen(QPen(QColor('#0a4fbf'), 2))
            p.drawLine(m, g)
            p.setBrush(QBrush(QColor('white')))
            p.drawEllipse(g, 6, 6)
            for q in esq:
                p.drawRect(QRectF(q.x() - 5, q.y() - 5, 10, 10))


class HerramientaCuadrante(QgsMapTool):
    """Tres clics para dibujar. Después: esquinas cambian el tamaño, el círculo gira y el interior mueve."""
    moviendo = pyqtSignal(object)      # Cuadrante mientras se arrastra
    terminado = pyqtSignal(object, bool)  # Cuadrante, es_nuevo
    aviso = pyqtSignal(str)

    def __init__(self, canvas, dibujo):
        super().__init__(canvas)
        self.d = dibujo
        self.pts, self.utm, self.dibujando, self.agarre, self.antes = [], None, False, None, None

    def empezar(self):
        if not self.dibujando:
            self.antes = self.d.cuad
        self.pts, self.dibujando, self.agarre = [], True, None
        self.d.trazo, self.d.tiradores = [], False
        self.d.update()
        self.setCursor(Qt.CursorShape.CrossCursor)

    def activate(self):
        super().activate()
        self.d.tiradores = not self.dibujando
        self.d.update()

    def deactivate(self):
        if self.agarre or self.dibujando:
            self.moviendo.emit(self.antes)
        self.pts, self.dibujando, self.agarre = [], False, None
        self.d.trazo, self.d.tiradores = [], False
        self.d.update()
        super().deactivate()

    def _utm(self, p, crs):
        return QgsCoordinateTransform(self.canvas().mapSettings().destinationCrs(), crs, QgsProject.instance()).transform(p)

    def _de_tres(self, c):
        a, b = (self._utm(q, self.utm) for q in self.pts)
        return Cuadrante.de_tres_puntos(a, b, self._utm(c, self.utm), self.utm)

    def _en(self, pos):
        """Qué hay bajo el cursor: ('esquina', i), ('giro',), ('mover',) o None."""
        if not self.d.cuad or not self.d.cuad.e:
            return None
        cerca = lambda q, r: math.hypot(q.x() - pos.x(), q.y() - pos.y()) <= r
        if cerca(self.d.tirador_giro()[1], 11):
            return ('giro',)
        esq = self.d.esquinas()
        for i, q in enumerate(esq):
            if cerca(q, 10):
                return ('esquina', i)
        if QPolygonF(esq).containsPoint(QPointF(pos.x(), pos.y()), Qt.FillRule.OddEvenFill):
            return ('mover',)
        return None

    def canvasPressEvent(self, e):
        if self.dibujando or e.button() != Qt.MouseButton.LeftButton:
            return
        self.agarre = self._en(e.pos())
        if self.agarre:
            self.antes = self.d.cuad
            self.inicio = self._utm(self.toMapCoordinates(e.pos()), self.antes.crs)

    def _arrastrado(self, pos):
        m, c = self._utm(self.toMapCoordinates(pos), self.antes.crs), self.antes
        if self.agarre[0] == 'mover':
            return c.movido(m.x() - self.inicio.x(), m.y() - self.inicio.y())
        if self.agarre[0] == 'esquina':
            return c.con_esquina(self.agarre[1], m)
        o = c.centro()
        ang = lambda q: math.degrees(math.atan2(q.y() - o.y(), q.x() - o.x()))
        return c.girado(ang(m) - ang(self.inicio))

    def canvasMoveEvent(self, e):
        p = self.toMapCoordinates(e.pos())
        if self.dibujando:
            if len(self.pts) == 1:
                self.d.trazo = self.pts + [p]
                self.d.update()
            elif len(self.pts) == 2:
                c = self._de_tres(p)
                if c:
                    self.d.trazo = []
                    self.moviendo.emit(c)
            return
        if self.agarre:
            self.moviendo.emit(self._arrastrado(e.pos()))
            return
        q = self._en(e.pos())
        F = Qt.CursorShape
        self.setCursor({None: F.ArrowCursor, 'mover': F.SizeAllCursor, 'giro': F.PointingHandCursor, 'esquina': F.CrossCursor}[q[0] if q else None])

    def canvasReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.dibujando:
            p = self.toMapCoordinates(e.pos())
            if len(self.pts) < 2:
                if not self.pts:
                    try:
                        self.utm = crs_metrico(QgsGeometry.fromPointXY(p), self.canvas().mapSettings().destinationCrs(), QgsProject.instance())
                    except ErrorCorte:
                        self.aviso.emit('El mapa no tiene un sistema de coordenadas definido.')
                        return
                elif self._utm(p, self.utm).distance(self._utm(self.pts[0], self.utm)) < Cuadrante.MINIMO:
                    return
                self.pts.append(p)
                return
            c = self._de_tres(p)
            if c:
                self.pts, self.dibujando = [], False
                self.d.trazo, self.d.tiradores = [], True
                self.terminado.emit(c, True)
        elif self.agarre:
            c = self._arrastrado(e.pos())
            movio = self._utm(self.toMapCoordinates(e.pos()), self.antes.crs).distance(self.inicio) > 0
            self.agarre = None
            if movio:
                self.terminado.emit(c, False)

    def keyPressEvent(self, e):
        if e.key() != Qt.Key.Key_Escape:
            return
        if self.dibujando:
            self.empezar()
            self.moviendo.emit(self.antes)
        elif self.agarre:
            self.agarre = None
            self.moviendo.emit(self.antes)
