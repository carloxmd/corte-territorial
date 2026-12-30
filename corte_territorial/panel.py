"""Panel del plugin: opciones en tres pestañas, vista previa y lista de cortes."""
import html
import json
import os
import re

from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPen
from qgis.PyQt.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget)
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsFeature, QgsFeatureRequest, QgsGeometry, QgsMapLayerProxyModel,
    QgsPointXY, QgsProject, QgsRectangle, QgsSettings, QgsVectorLayer)
from qgis.gui import QgsColorButton, QgsDockWidget, QgsFieldComboBox, QgsMapLayerComboBox, QgsRubberBand, QgsVertexMarker

from . import archivo, datos, nucleo, serie
from .lamina import Lamina, n, paso_redondo, pdf
from .mapa import LINEA, DibujarLinea, DibujoSerie, HerramientaCuadrante

COLORES = ['#c41e3a', '#1f6f8b', '#c77d0a', '#4f7d3a', '#7a4b94']


class FilaCapa(QWidget):
    """Una capa de áreas o de referencia, con su campo de nombre y su color."""
    cambio = pyqtSignal()
    quitar = pyqtSignal(object)

    def __init__(self, color, filtro):
        super().__init__()
        self.capa = QgsMapLayerComboBox()
        self.capa.setFilters(filtro)
        self.campo = QgsFieldComboBox()
        self.campo.setAllowEmptyFieldName(True)
        self.campo.setToolTip('Campo con el nombre. Vacío: se usa el nombre de la capa.')
        self.rotulo = QLineEdit()
        self.rotulo.setPlaceholderText('Opcional, p. ej. Terreno')
        self.rotulo.setToolTip('Si escribes un nombre, reemplaza al del campo en todos los elementos de esta capa.')
        self.color = QgsColorButton()
        self.color.setColor(QColor(color))
        self.color.setFixedWidth(44)
        self.simb = QCheckBox('Color de la capa')
        self.simb.setToolTip('Usa el color que cada elemento tiene en el mapa. Útil para una zonificación.')
        self.sel = QCheckBox('Solo selección')
        self.sel.setToolTip('Considera únicamente los elementos seleccionados en el mapa.')
        x = QToolButton()
        x.setText('×')
        x.setToolTip('Quitar')
        arriba, abajo, forma, caja = QHBoxLayout(), QHBoxLayout(), QFormLayout(), QVBoxLayout(self)
        for w in (self.capa, self.campo):
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        arriba.addWidget(self.capa, 1)
        arriba.addWidget(self.color)
        arriba.addWidget(x)
        forma.addRow('Nombre', self.rotulo)
        forma.addRow('o campo', self.campo)
        abajo.addWidget(self.simb)
        abajo.addWidget(self.sel)
        abajo.addStretch()
        caja.setContentsMargins(0, 0, 0, 8)
        caja.addLayout(arriba)
        caja.addLayout(forma)
        caja.addLayout(abajo)
        self.capa.layerChanged.connect(self._capa)
        self.campo.fieldChanged.connect(lambda *_: self.cambio.emit())
        self.rotulo.textChanged.connect(lambda *_: self.cambio.emit())
        self.color.colorChanged.connect(lambda *_: self.cambio.emit())
        self.simb.toggled.connect(lambda *_: self.cambio.emit())
        self.sel.toggled.connect(lambda *_: self.cambio.emit())
        x.clicked.connect(lambda: self.quitar.emit(self))
        self._capa(self.capa.currentLayer())

    def _capa(self, capa):
        self.campo.setLayer(capa)
        if capa:
            i = capa.fields().lookupField(capa.displayField())
            # Un número (código o área) no sirve de rótulo, aunque esté guardado como texto.
            sirve = i >= 0 and not capa.fields()[i].isNumeric()
            if sirve:
                valor = next((str(e[i]) for e in capa.getFeatures(QgsFeatureRequest().setLimit(1))), '')
                sirve = any(ch.isalpha() for ch in valor) and valor != 'NULL'
            self.campo.setField(capa.fields()[i].name() if sirve else '')
        self.cambio.emit()

    def config(self):
        if not self.capa.currentLayer():
            return None
        return {'capa': self.capa.currentLayer(), 'rotulo': self.rotulo.text().strip(), 'campo': self.campo.currentField(), 'color': self.color.color().name(),
                'simbologia': self.simb.isChecked(), 'seleccion': self.sel.isChecked()}


class ListaCapas(QGroupBox):
    cambio = pyqtSignal()

    def __init__(self, titulo, boton, filtro, color=None):
        super().__init__(titulo)
        self.filtro, self.fijo, self.filas = filtro, color, []
        self.caja = QVBoxLayout(self)
        b = QPushButton(boton)
        b.clicked.connect(lambda: self.agregar())
        self.caja.addWidget(b)

    def agregar(self):
        f = FilaCapa(self.fijo or COLORES[len(self.filas) % len(COLORES)], self.filtro)
        self.filas.append(f)
        self.caja.insertWidget(self.caja.count() - 1, f)
        f.cambio.connect(self.cambio)
        f.quitar.connect(self._quitar)
        self.cambio.emit()
        return f

    def _quitar(self, f):
        self.filas.remove(f)
        self.caja.removeWidget(f)
        f.hide()
        f.deleteLater()
        self.cambio.emit()

    def config(self):
        return [c for c in (f.config() for f in self.filas) if c]


class Elegir(QDialog):
    """Lista de los cortes guardados en un archivo."""

    def __init__(self, padre, ruta, filas):
        super().__init__(padre)
        self.setWindowTitle('Abrir corte guardado')
        self.resize(620, 320)
        self.lista = QListWidget()
        for f in filas:
            w = QListWidgetItem('%s\n%s   ·   %s   ·   DEM %s' % (f['nombre'], f['contenido'], f['fecha'], f['dem']))
            w.setData(Qt.ItemDataRole.UserRole, f['nombre'])
            self.lista.addItem(w)
        self.lista.setCurrentRow(0)
        self.lista.itemDoubleClicked.connect(lambda _: self.accept())
        botones = QDialogButtonBox()
        botones.addButton('Abrir', QDialogButtonBox.ButtonRole.AcceptRole)
        botones.addButton('Cancelar', QDialogButtonBox.ButtonRole.RejectRole)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        caja = QVBoxLayout(self)
        caja.addWidget(QLabel(os.path.basename(ruta)))
        caja.addWidget(self.lista)
        caja.addWidget(botones)

    def nombre(self):
        w = self.lista.currentItem()
        return w.data(Qt.ItemDataRole.UserRole) if w else None


class Vista(QWidget):
    """Lámina ajustada al espacio. Al pasar el cursor informa el corte y la distancia."""
    posicion = pyqtSignal(object)      # (índice del corte, distancia) o None
    doble = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.lamina, self.mensaje, self.guia = None, '', None
        self.setMouseTracking(True)
        self.setMinimumSize(QSize(320, 180))

    def mostrar(self, lamina, mensaje=''):
        self.lamina, self.mensaje, self.guia = lamina, mensaje, None
        self.update()

    def _marco(self):
        s = min((self.width() - 16) / self.lamina.ancho, (self.height() - 16) / self.lamina.alto)
        return s, (self.width() - s * self.lamina.ancho) / 2, (self.height() - s * self.lamina.alto) / 2

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor('#8d8d8d'))
        if not self.lamina:
            p.setPen(QColor('white'))
            p.drawText(self.rect().adjusted(20, 20, -20, -20), int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap), self.mensaje)
            return
        s, x, y = self._marco()
        p.translate(x, y)
        p.scale(s, s)
        p.fillRect(QRectF(0, 0, self.lamina.ancho, self.lamina.alto), QColor('white'))
        self.lamina.pintar(p)
        if self.guia:
            _, d, arriba, abajo = self.guia
            p.setPen(QPen(QColor('#0a6cff'), .3))
            q = self.lamina.x_de(d)
            p.drawLine(QPointF(q, arriba), QPointF(q, abajo))

    def _leer(self, e):
        if not self.lamina:
            return None
        s, x, y = self._marco()
        pos = e.position() if hasattr(e, 'position') else e.localPos()
        return self.lamina.leer((pos.x() - x) / s, (pos.y() - y) / s)

    def mouseMoveEvent(self, e):
        self.guia = self._leer(e)
        self.posicion.emit(self.guia[:2] if self.guia else None)
        self.update()

    def mouseDoubleClickEvent(self, e):
        g = self._leer(e)
        if g:
            self.doble.emit(g[0])

    def leaveEvent(self, _):
        self.guia = None
        self.posicion.emit(None)
        self.update()


class Panel(QgsDockWidget):
    INICIO = 'Elige un DEM y dibuja la línea de corte en el mapa.'
    INICIO_SERIE = 'Elige un DEM y pulsa «Dibujar cuadrante».\nDos clics marcan el lado de partida y un tercero, el fondo.'

    def __init__(self, iface):
        super().__init__('Corte Territorial', iface.mainWindow())
        self.setObjectName('CorteTerritorial')
        self.iface, self.canvas = iface, iface.mapCanvas()
        self.linea, self.crs, self.corte = None, None, None
        self.cuad, self.serie, self.excluidas = None, None, set()
        self.laminas, self.pagina, self.ampliado, self.sueltas = [], 0, None, None
        self.tamanos = {False: 0, True: 1}      # A4 para un corte, A3 para la serie
        self._llenando = False
        self.guardado, self.limpio, self.falta_dem = '', None, ''     # último nombre, estado al guardar, DEM que no se encontró

        self.banda = QgsRubberBand(self.canvas, LINEA)
        self.banda.setColor(QColor('#0a6cff'))
        self.banda.setWidth(2)
        self.dibujo, self.dibujo_uno = DibujoSerie(self.canvas), DibujoSerie(self.canvas)
        self.ubicacion = None      # datos del plano de un solo corte
        self.marca = QgsVertexMarker(self.canvas)
        self.marca.setColor(QColor('#0a6cff'))
        self.marca.setPenWidth(3)
        self.marca.hide()
        self.lapiz = DibujarLinea(self.canvas, self.banda)
        self.lapiz.terminada.connect(self._dibujada)
        self.herr = HerramientaCuadrante(self.canvas, self.dibujo)
        self.herr.moviendo.connect(self._moviendo)
        self.herr.terminado.connect(self._cuadrante)
        self.herr.aviso.connect(self._avisar)

        # Dos esperas: recalcular cotas es lento; recomponer la lámina, no.
        self.espera, self.espera_lam = QTimer(self), QTimer(self)
        for t, f in ((self.espera, self.actualizar), (self.espera_lam, self.componer)):
            t.setSingleShot(True)
            t.setInterval(250)
            t.timeout.connect(f)
        self._armar()
        self._modo()
        self.canvas.destinationCrsChanged.connect(self._redibujar)

    @property
    def en_serie(self):
        return self.b_serie.isChecked()

    # Interfaz -------------------------------------------------------------
    def _armar(self):
        calcula = lambda *_: self.espera.start()
        compone = lambda *_: self.espera_lam.start()
        P = QgsMapLayerProxyModel.Filter if hasattr(QgsMapLayerProxyModel, 'Filter') else QgsMapLayerProxyModel

        self.b_uno, self.b_serie = QPushButton('Un corte'), QPushButton('Cortes en serie')
        grupo, modos = QButtonGroup(self), QHBoxLayout()
        for b in (self.b_uno, self.b_serie):
            b.setCheckable(True)
            b.setStyleSheet('QPushButton:checked{background:#2f6fb7;color:white;font-weight:bold}')
            grupo.addButton(b)
            modos.addWidget(b)
        self.b_uno.setChecked(True)
        self.b_serie.toggled.connect(self._modo)

        # 1. Trazo
        trazo = QWidget()
        f = QFormLayout(trazo)
        self.dem = QgsMapLayerComboBox()
        self.dem.setFilters(P.RasterLayer)
        self.dem.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.banda_dem = QSpinBox()
        self.banda_dem.setMinimum(1)
        f.addRow('DEM', self.dem)
        f.addRow('Banda', self.banda_dem)
        self.caja_uno, self.caja_serie = QWidget(), QWidget()
        u, q = QVBoxLayout(self.caja_uno), QFormLayout(self.caja_serie)
        u.setContentsMargins(0, 0, 0, 0)
        q.setContentsMargins(0, 0, 0, 0)
        dibujar, usar = QPushButton('Dibujar línea'), QPushButton('Usar línea seleccionada')
        dibujar.setToolTip('Clic: vértice. Clic derecho o Enter: terminar. Esc: empezar de nuevo.')
        usar.setToolTip('Toma la línea seleccionada en la capa activa.')
        dibujar.clicked.connect(lambda: self.canvas.setMapTool(self.lapiz))
        usar.clicked.connect(self._usar)
        u.addWidget(dibujar)
        u.addWidget(usar)
        b_cuad, self.b_ajustar, self.b_borrar = QPushButton('Dibujar cuadrante'), QPushButton('Mover o girar'), QPushButton('Borrar')
        b_cuad.setToolTip('Dos clics marcan el lado de partida; el tercero, el fondo. Esc: empezar de nuevo.')
        self.b_ajustar.setToolTip('Arrastra el interior para mover, una esquina para cambiar el tamaño o el círculo para girar.')
        b_cuad.clicked.connect(self._empezar_cuadrante)
        self.b_ajustar.clicked.connect(lambda: self.canvas.setMapTool(self.herr))
        self.b_borrar.clicked.connect(self._borrar_cuadrante)
        fila = QHBoxLayout()
        fila.addWidget(self.b_ajustar)
        fila.addWidget(self.b_borrar)
        self.b_capa = QToolButton()
        self.b_capa.setText('Usar capa de líneas')
        self.b_capa.setToolTip('Cada línea de la capa es un corte. Si hay líneas seleccionadas, usa solo esas.')
        self.b_capa.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.b_capa.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.menu_capas = QMenu(self.b_capa)
        self.menu_capas.aboutToShow.connect(self._listar_capas)
        self.b_capa.setMenu(self.menu_capas)
        q.addRow(b_cuad)
        q.addRow(self.b_capa)
        q.addRow(fila)
        self.lado = QComboBox()
        self.distancia = QDoubleSpinBox()
        self.distancia.setRange(1, 100000)
        self.distancia.setDecimals(1)
        self.distancia.setSingleStep(10)
        self.distancia.setSuffix(' m')
        self.distancia.setValue(100)
        self.distancia.setKeyboardTracking(False)
        self.giro = QDoubleSpinBox()
        self.giro.setRange(-90, 90)
        self.giro.setDecimals(1)
        self.giro.setSuffix('°')
        self.giro.setKeyboardTracking(False)
        self.giro.setToolTip('Ángulo del primer lado dibujado respecto del eje este-oeste.')
        self.omitir = QCheckBox('Omitir los cortes que no cruzan el área')
        self.renombrar = QCheckBox('Renombrar en orden los cortes incluidos')
        self.renombrar.setChecked(True)
        self.renombrar.setToolTip('Las letras se reparten solo entre los cortes incluidos, sin saltos.\nSi cambias la selección, las letras cambian.')
        self._conservar = False      # se desactivó sola para respetar las letras de una capa
        self.info = QLabel(' ')
        self.info.setWordWrap(True)
        self.info.setStyleSheet('background:#eaf2fb;color:#222;padding:6px;border-left:3px solid #2f6fb7')
        q.addRow('Lado de partida', self.lado)
        q.addRow('Distancia', self.distancia)
        q.addRow('Giro', self.giro)
        q.addRow(self.omitir)
        q.addRow(self.renombrar)
        q.addRow(self.info)
        self.lado.currentIndexChanged.connect(self._reparte)
        self.distancia.valueChanged.connect(self._reparte)
        self.giro.valueChanged.connect(self._girar)
        self.omitir.toggled.connect(compone)
        self.renombrar.toggled.connect(compone)
        invertir = QPushButton('Invertir sentido')
        invertir.clicked.connect(self._invertir)
        self.invertida = False
        f.addRow(self.caja_uno)
        f.addRow(self.caja_serie)
        f.addRow(invertir)

        # 2. Capas
        self.areas = ListaCapas('Áreas que se marcan', '+ Agregar área', P.PolygonLayer | P.LineLayer)
        self.areas.setToolTip('Polígonos, o líneas cerradas que encierran un área.')
        self.refs = ListaCapas('Referencias: vías, ríos, límites', '+ Agregar referencia', P.PolygonLayer | P.LineLayer, '#1f5fa8')
        capas = QWidget()
        v = QVBoxLayout(capas)
        v.addWidget(self.areas)
        v.addWidget(self.refs)
        v.addStretch()

        # 3. Lámina
        lam = QWidget()
        g = QFormLayout(lam)
        self.titulo, self.letra, self.fuente = QLineEdit(), QLineEdit('A'), QLineEdit()
        self.titulo.setPlaceholderText('Automático')
        self.letra.setMaxLength(3)
        self.letra.setToolTip('En una serie, es la primera letra. También puede ser un número.')
        self.fuente.setPlaceholderText('Nombre de la capa DEM')
        self.tamano = QComboBox()
        self.tamano.addItems(['A4', 'A3'])
        self.escala = QSpinBox()
        self.escala.setRange(0, 5000000)
        self.escala.setSingleStep(500)
        self.escala.setPrefix('1:')
        self.escala.setSpecialValueText('Automática')
        self.ev = QDoubleSpinBox()
        self.ev.setRange(0, 50)
        self.ev.setSingleStep(.5)
        self.ev.setDecimals(1)
        self.ev.setSuffix(' ×')
        self.ev.setSpecialValueText('Automática')
        self.por_pagina = QSpinBox()
        self.por_pagina.setRange(0, 20)
        self.por_pagina.setSpecialValueText('Automático')
        self.con_plano, self.con_tabla = QCheckBox('Incluir plano de ubicación'), QCheckBox('Incluir tabla de medidas')
        self.con_plano.setChecked(True)
        self.con_tabla.setChecked(True)
        for t, w in (('Título', self.titulo), ('Letra', self.letra), ('Fuente', self.fuente), ('Tamaño', self.tamano),
                     ('Escala horizontal', self.escala), ('Exageración vertical', self.ev), ('Cortes por página', self.por_pagina)):
            g.addRow(t, w)
        g.addRow(self.con_plano)
        g.addRow(self.con_tabla)

        self.pestanas = QTabWidget()
        for w, t in ((trazo, '1. Trazo'), (capas, '2. Capas'), (lam, '3. Lámina')):
            s = QScrollArea()
            s.setWidgetResizable(True)
            s.setWidget(w)
            s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.pestanas.addTab(s, t)
        self.exportar = QToolButton()
        self.exportar.setText('Exportar')
        self.exportar.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.exportar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.exportar.setEnabled(False)
        self._menu()
        firma = QLabel('Desarrollado por MSc. Arq. Carlos Morales Dávila')
        firma.setEnabled(False)
        izquierda = QWidget()
        caja = QVBoxLayout(izquierda)
        caja.addLayout(modos)
        caja.addWidget(self.pestanas, 1)
        guardar, abrir, archivos = QPushButton('Guardar corte'), QPushButton('Abrir corte guardado'), QHBoxLayout()
        guardar.setToolTip('Guarda las líneas, el cuadrante y la configuración en un GeoPackage.')
        guardar.clicked.connect(lambda: self.guardar_corte())
        abrir.clicked.connect(lambda: self.abrir_corte())
        guardar.setEnabled(False)
        self.b_guardar = guardar
        for w in (guardar, abrir):
            archivos.addWidget(w)
        caja.addLayout(archivos)
        caja.addWidget(self.exportar)
        caja.addWidget(firma)
        ancho = max(w.minimumSizeHint().width() for w in (trazo, lam, FilaCapa('#000000', P.LineLayer)))
        izquierda.setMinimumWidth(ancho + 80)

        # Vista previa
        derecha = QWidget()
        d = QVBoxLayout(derecha)
        d.setContentsMargins(0, 0, 0, 0)
        self.volver, self.rotulo = QPushButton('← Volver a la serie'), QLabel('Vista previa')
        self.ant, self.num, self.sig = QToolButton(), QLabel(), QToolButton()
        self.ant.setText('◂')
        self.sig.setText('▸')
        self.ant.clicked.connect(lambda: self._pasar(-1))
        self.sig.clicked.connect(lambda: self._pasar(1))
        self.volver.clicked.connect(lambda: self._ampliar(None))
        barra = QHBoxLayout()
        barra.addWidget(self.volver)
        barra.addWidget(self.rotulo)
        barra.addStretch()
        for w in (self.ant, self.num, self.sig):
            barra.addWidget(w)
        self.vista, self.lectura = Vista(), QLabel(' ')
        self.vista.posicion.connect(self._cursor)
        self.vista.doble.connect(self._ampliar)
        d.addLayout(barra)
        d.addWidget(self.vista, 1)
        d.addWidget(self.lectura)

        # Lista de cortes
        self.caja_lista = QWidget()
        l = QVBoxLayout(self.caja_lista)
        l.setContentsMargins(4, 4, 4, 4)
        l.addWidget(QLabel('<b>Cortes incluidos</b>'))
        self.lista = QListWidget()
        ayuda = QLabel('Clic: se resalta en el mapa.\nDoble clic: se abre en grande.')
        ayuda.setEnabled(False)
        l.addWidget(self.lista, 1)
        l.addWidget(ayuda)
        self.lista.itemChanged.connect(self._marcado)
        self.lista.currentRowChanged.connect(self._resaltar)
        self.lista.itemDoubleClicked.connect(lambda i: self._ampliar(self.lista.row(i)))

        s = QSplitter()
        for w in (izquierda, derecha, self.caja_lista):
            s.addWidget(w)
        s.setStretchFactor(1, 1)
        s.setSizes([380, 900, 190])
        self.setWidget(s)

        self.dem.layerChanged.connect(self._dem)
        for senal in (self.banda_dem.valueChanged, self.areas.cambio, self.refs.cambio, self.letra.textChanged):
            senal.connect(calcula)
        for senal in (self.titulo.textChanged, self.fuente.textChanged, self.escala.valueChanged, self.ev.valueChanged,
                      self.por_pagina.valueChanged, self.con_plano.toggled, self.con_tabla.toggled):
            senal.connect(compone)
        self.tamano.currentIndexChanged.connect(self._tamano)
        self._dem(self.dem.currentLayer())

    def _menu(self):
        menu = QMenu(self.exportar)
        for t, ext in (('SVG (Illustrator)', 'svg'), ('PDF (InDesign, impresión)', 'pdf'), ('PNG a 300 dpi', 'png'),
                       ('DXF (AutoCAD), escala vertical real', 'dxf'), ('DXF con la exageración de la lámina', 'dxfx'), ('Tablas CSV (Excel)', 'csv')):
            menu.addAction(t).triggered.connect(lambda _=False, e=ext: self._exportar([e]))
        menu.addSeparator()
        menu.addAction('Todo en una carpeta').triggered.connect(lambda: self._exportar(['svg', 'pdf', 'png', 'dxf', 'csv']))
        self.sub_sueltos = menu.addMenu('Un archivo por corte')
        for t, ext in (('SVG', 'svg'), ('PDF', 'pdf'), ('PNG a 300 dpi', 'png'), ('DXF, escala vertical real', 'dxf')):
            self.sub_sueltos.addAction(t).triggered.connect(lambda _=False, e=ext: self._exportar_sueltos(e))
        self.a_lineas = menu.addAction('Líneas de corte como capa')
        self.a_lineas.triggered.connect(lambda: self.capa_lineas())
        self.exportar.setMenu(menu)

    def _modo(self, *_):
        s = self.en_serie
        self.caja_uno.setVisible(not s)
        for w in (self.caja_serie, self.caja_lista, self.por_pagina, self.con_tabla):
            w.setVisible(s)
        etiqueta = self.por_pagina.parentWidget().layout().labelForField(self.por_pagina)
        etiqueta.setVisible(s)
        self.sub_sueltos.menuAction().setVisible(s)
        self.a_lineas.setVisible(s)
        self.tamano.blockSignals(True)
        self.tamano.setCurrentIndex(self.tamanos[s])
        self.tamano.blockSignals(False)
        self.banda.setVisible(not s)
        self.dibujo.setVisible(s)
        self.dibujo_uno.setVisible(not s)
        if self.canvas.mapTool() in (self.lapiz, self.herr):
            self.canvas.unsetMapTool(self.canvas.mapTool())
        self.ampliado = None
        self.actualizar()

    def _tamano(self, i):
        self.tamanos[self.en_serie] = i
        self.espera_lam.start()

    def _dem(self, capa):
        self.banda_dem.setMaximum(max(1, capa.bandCount()) if capa else 1)
        self.espera.start()

    # Línea ----------------------------------------------------------------
    def _dibujada(self, g):
        self._fijar(g, self.canvas.mapSettings().destinationCrs())

    def _usar(self):
        capa = self.iface.activeLayer()
        sel = capa.selectedFeatures() if hasattr(capa, 'selectedFeatures') else []
        if len(sel) != 1 or sel[0].geometry().type() != LINEA:
            self._avisar('Selecciona una sola línea en la capa activa y vuelve a intentarlo.')
            return
        try:
            self._fijar(serie.una_linea(sel[0].geometry()), capa.crs())
        except nucleo.ErrorCorte as e:
            self._avisar(str(e))

    def _listar_capas(self):
        self.menu_capas.clear()
        capas = [c for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsVectorLayer) and c.geometryType() == LINEA]
        for c in sorted(capas, key=lambda c: c.name().lower()):
            marcadas = c.selectedFeatureCount()
            texto = c.name() + ('   (%d seleccionadas)' % marcadas if marcadas else '')
            self.menu_capas.addAction(texto.replace('&', '&&')).triggered.connect(lambda _=False, i=c.id(): self.usar_capa(QgsProject.instance().mapLayer(i)))
        if not capas:
            self.menu_capas.addAction('No hay capas de líneas en el proyecto').setEnabled(False)

    def usar_capa(self, capa):
        """Toma como serie las líneas de una capa, o solo las seleccionadas."""
        if capa is None:
            return
        campo, entidades = capa.fields().lookupField('corte'), []
        incluido = capa.fields().lookupField('incluido')
        for f in capa.selectedFeatures() if capa.selectedFeatureCount() else capa.getFeatures():
            if incluido >= 0 and f[incluido] == 0 and not capa.selectedFeatureCount():
                continue      # omitido al guardar
            if f.hasGeometry() and not f.geometry().isEmpty():
                valor = f[campo] if campo >= 0 else None
                entidades.append((f.geometry(), valor if isinstance(valor, str) else None))
            if len(entidades) > serie.MAX_CORTES:
                break
        try:
            lineas = serie.Lineas.de_entidades(entidades, capa.crs(), QgsProject.instance(), capa.name())
        except nucleo.ErrorCorte as e:
            self._avisar(str(e))
            return
        if self.canvas.mapTool() is self.herr:
            self.canvas.unsetMapTool(self.herr)
        self.cuad, self.excluidas, self.ampliado, self.invertida = lineas, set(), None, False
        self._sin_senal(self.lado, self.lado.clear)
        if lineas.letras and self.renombrar.isChecked():
            self._conservar = True
            self._sin_senal(self.renombrar, lambda: self.renombrar.setChecked(False))
        self.actualizar()

    def _invertir(self):
        if self.en_serie:
            self.invertida = not self.invertida
            self.actualizar()
        elif self.linea:
            self._fijar(QgsGeometry.fromPolylineXY(self.linea.asPolyline()[::-1]), self.crs)

    def _fijar(self, g, crs):
        self.linea, self.crs = g, crs
        self._redibujar()
        self.actualizar()

    def _redibujar(self):
        self.banda.reset(LINEA)      # la banda solo se usa mientras se dibuja
        d = self.dibujo_uno
        d.cuad, d.lineas = None, []
        if self.linea:
            try:
                d.cuad = serie.Lineas.de_entidades([(self.linea, None)], self.crs, QgsProject.instance())
                d.lineas, d.letras = d.cuad.lineas(), [self.letra.text().strip() or 'A']
            except (nucleo.ErrorCorte, QgsCsException):
                d.cuad = None
        d.update()
        self.dibujo.update()

    # Cuadrante ------------------------------------------------------------
    def _empezar_cuadrante(self):
        self.canvas.setMapTool(self.herr)
        self.herr.empezar()

    def _borrar_cuadrante(self):
        if self.canvas.mapTool() is self.herr:
            self.canvas.unsetMapTool(self.herr)
        self.cuad, self.excluidas = None, set()
        self.actualizar()

    def _moviendo(self, c):
        """Mientras se arrastra solo se mueven las líneas; las cotas se leen al soltar."""
        self._lineas_en_mapa(c)

    def _cuadrante(self, c, nuevo):
        self.cuad = c
        if nuevo:
            self.excluidas, self.ampliado = set(), None
            if self._conservar:
                self._conservar = False
                self.renombrar.setChecked(True)
            fondo = c.fondo(0)
            self._sin_senal(self.lado, lambda: self._llenar_lados(0))
            if not 2 <= int(fondo / self.distancia.value()) + 1 <= 26:
                self._sin_senal(self.distancia, lambda: self.distancia.setValue(paso_redondo(fondo, 8)))
        else:
            self._sin_senal(self.lado, lambda: self._llenar_lados(max(0, self.lado.currentIndex())))
        self._sin_senal(self.giro, lambda: self.giro.setValue(c.giro()))
        self.actualizar()

    @staticmethod
    def _sin_senal(w, f):
        w.blockSignals(True)
        f()
        w.blockSignals(False)

    def _llenar_lados(self, i):
        self.lado.clear()
        self.lado.addItems(self.cuad.lados())
        self.lado.setCurrentIndex(i)

    def _reparte(self, *_):
        """Cambió el reparto de los cortes: las letras ya no designan a los mismos."""
        if self.cuad and not self.cuad.e:
            return
        self.excluidas, self.ampliado = set(), None
        if self.cuad:
            self._lineas_en_mapa(self.cuad)
            self.espera.start()

    def _girar(self, grados):
        if self.cuad and self.cuad.e:
            self._cuadrante(self.cuad.girado(grados - self.cuad.giro()), False)

    def _lineas_en_mapa(self, c):
        d = self.dibujo
        d.cuad, d.lineas = c, []
        if c:
            try:
                d.lineas = c.lineas(max(0, self.lado.currentIndex()), self.distancia.value(), self.invertida)
            except nucleo.ErrorCorte as e:
                self.info.setText(str(e))
            d.letras = getattr(c, 'letras', None) or serie.nombres(self.letra.text(), len(d.lineas))
            if self.renombrar.isChecked() and (self.excluidas or self.omitir.isChecked()) and self.dem.currentLayer():
                d.letras = [''] * len(d.lineas)      # se sabrán al leer las cotas
            if not c.e:
                self.info.setText('<b>%d cortes</b> de «%s».' % (len(d.lineas), html.escape(c.capa if len(c.capa) <= 22 else c.capa[:21] + '…')))
            elif d.lineas:
                a, b = d.lineas[0]
                self.info.setText('<b>%d cortes</b> de %s m cada uno.' % (len(d.lineas), n(a.distance(b))))
        else:
            self.info.setText('Dibuja un cuadrante en el mapa o usa una capa de líneas.')
        self.b_borrar.setEnabled(c is not None)
        for b in (self.b_ajustar, self.lado, self.giro):
            b.setEnabled(bool(c and c.e))
        self.distancia.setEnabled(not c or bool(c.e))
        d.update()

    # Cálculo --------------------------------------------------------------
    def actualizar(self):
        """Vuelve a leer las cotas y recompone la lámina."""
        self.espera.stop()
        self.corte = self.serie = self.ubicacion = None
        self.marca.hide()
        dem = self.dem.currentLayer()
        self.mensaje = self.INICIO_SERIE if self.en_serie else self.INICIO
        if self.falta_dem and not dem and (self.cuad if self.en_serie else self.linea):
            self.mensaje = 'No se encontró el DEM «%s». Agrégalo al proyecto y elígelo en la pestaña 1. Trazo.' % self.falta_dem
        if self.en_serie:
            self._lineas_en_mapa(self.cuad)
        try:
            if dem and self.en_serie and self.cuad:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    self.serie = serie.calcular(self.cuad, max(0, self.lado.currentIndex()), self.distancia.value(), dem, QgsProject.instance(),
                                                self.areas.config(), self.refs.config(), self.banda_dem.value(), self.letra.text(), self.invertida)
                finally:
                    QApplication.restoreOverrideCursor()
            elif dem and not self.en_serie and self.linea:
                self.corte = nucleo.calcular(self.linea, self.crs, dem, QgsProject.instance(),
                                             self.areas.config(), self.refs.config(), self.banda_dem.value())
                self.ubicacion = serie.de_un_corte(self.linea, self.crs, self.corte, dem, QgsProject.instance(), self.areas.config(), self.banda_dem.value())
        except nucleo.ErrorCorte as e:
            self.mensaje = str(e)
        except Exception as e:   # se muestra en el panel en vez de interrumpir QGIS
            self.mensaje = 'No se pudo calcular el corte: %s' % e
        self.componer()

    def _opciones(self):
        return (self.tamano.currentText(), self.titulo.text().strip(), self.escala.value() or None, self.ev.value() or None, self.fuente.text().strip())

    def componer(self):
        """Arma la lámina con las cotas ya leídas."""
        self.espera_lam.stop()
        tam, titulo, escala, ev, fuente = self._opciones()
        self.laminas, self.sueltas = [], None
        try:
            if self.serie:
                for i, it in enumerate(self.serie.items):
                    it.incluido = i not in self.excluidas and not (self.omitir.isChecked() and it.corte and not it.corte.tramos)
                self.serie.nombrar(self.letra.text(), self.renombrar.isChecked())
                self.laminas = serie.paginas(self.serie, tam, titulo, escala, ev, fuente, self.por_pagina.value() or None,
                                             self.con_plano.isChecked(), self.con_tabla.isChecked())
                if not self.laminas:
                    self.mensaje = 'No hay cortes incluidos. Marca al menos uno en la lista.'
            elif self.corte:
                letra = self.letra.text().strip() or 'A'
                self.ubicacion.items[0].letra = letra
                self.dibujo_uno.letras = [letra]
                self.dibujo_uno.update()
                self.laminas = [Lamina(self.corte, tam, titulo, letra, escala, ev, fuente, self.ubicacion if self.con_plano.isChecked() else None)]
        except nucleo.ErrorCorte as e:
            self.mensaje = str(e)
        except Exception as e:
            self.mensaje = 'No se pudo componer la lámina: %s' % e
        self._llenar_lista()
        self.pagina = min(self.pagina, max(0, len(self.laminas) - 1))
        self._mostrar()
        self.exportar.setEnabled(bool(self.laminas))
        self.b_guardar.setEnabled(bool(self.laminas))

    # Vista previa y lista -------------------------------------------------
    def _llenar_lista(self):
        actual = self.lista.currentRow()
        self._llenando = True
        self.lista.clear()
        grises = set()
        for i, it in enumerate(self.serie.items if self.serie else []):
            cruza = it.corte.cruzado() if it.corte else 0
            w = QListWidgetItem('%s    %s' % (it.rotulo, 'fuera del DEM' if not it.corte else n(cruza) + ' m' if cruza else 'sin cruce'))
            w.setCheckState(Qt.CheckState.Checked if it.corte and it.incluido else Qt.CheckState.Unchecked)
            if not it.corte or (self.omitir.isChecked() and not it.corte.tramos):
                w.setFlags(w.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            if not it.corte or not it.incluido:
                grises.add(i)
            self.lista.addItem(w)
        if 0 <= actual < self.lista.count():
            self.lista.setCurrentRow(actual)
        self._llenando = False
        if self.serie:
            self.dibujo.letras = [i.letra for i in self.serie.items]
        self.dibujo.grises = grises
        self.dibujo.resaltada = self.lista.currentRow() if self.lista.currentRow() >= 0 else None
        self.dibujo.update()

    def _marcado(self, w):
        if self._llenando or not self.serie:
            return
        i = self.lista.row(w)
        if w.checkState() == Qt.CheckState.Checked:
            self.excluidas.discard(i)
        else:
            self.excluidas.add(i)
        self.espera_lam.start()

    def _resaltar(self, i):
        if self._llenando or not self.serie:
            return
        self.dibujo.resaltada = i if i >= 0 else None
        self.dibujo.update()
        if self.ampliado is not None and i >= 0 and i != self.ampliado and self.serie.items[i].corte:
            self._ampliar(i)
            return
        for p, lam in enumerate(self.laminas):
            if i >= 0 and self.serie.items[i] in lam.items and p != self.pagina:
                self.pagina = p
                self._mostrar()

    def _ampliar(self, i):
        """Abre un corte en grande; None vuelve a la serie."""
        if i is not None and (not self.serie or not self.serie.items[i].corte):
            return
        self.ampliado = i
        if i is not None and self.lista.currentRow() != i:
            self.lista.setCurrentRow(i)
        self._mostrar()

    def _sueltas(self):
        if self.sueltas is None:
            self.sueltas = {id(i): lam for i, lam in serie.laminas_sueltas(self.serie, *self._opciones(), self.con_plano.isChecked())}
        return self.sueltas

    def _pasar(self, paso):
        if self.ampliado is None:
            self.pagina = max(0, min(len(self.laminas) - 1, self.pagina + paso))
            self._mostrar()
            return
        i = self.ampliado + paso
        while 0 <= i < len(self.serie.items):
            if self.serie.items[i].corte:
                self._ampliar(i)
                return
            i += paso

    def _mostrar(self):
        if self.ampliado is not None and (not self.serie or self.ampliado >= len(self.serie.items) or not self.serie.items[self.ampliado].corte):
            self.ampliado = None
        grande = self.ampliado is not None
        self.volver.setVisible(grande)
        if grande:
            it = self.serie.items[self.ampliado]
            self.vista.mostrar(self._sueltas()[id(it)])
            self.rotulo.setText('<b>Corte %s</b>' % it.rotulo)
            self.num.setText('%d de %d' % (self.ampliado + 1, len(self.serie.items)))
        else:
            self.vista.mostrar(self.laminas[self.pagina] if self.laminas else None, self.mensaje)
            self.rotulo.setText('<b>Vista previa</b>' + (' · lámina comparativa, ' + self.tamano.currentText() if self.en_serie else ''))
            self.num.setText('Página %d de %d' % (self.pagina + 1, len(self.laminas)))
        for w in (self.ant, self.num, self.sig):
            w.setVisible(grande or len(self.laminas) > 1)
        self._cursor(None)

    def _cursor(self, donde):
        corte, nombre = self.corte, ''
        if donde and self.serie:
            it = self.serie.items[self.ampliado if self.ampliado is not None else donde[0]]
            corte, nombre = it.corte, 'Corte %s   ·   ' % it.rotulo
        if donde is None or not corte:
            self.marca.hide()
            self.lectura.setText(' ')
            return
        d, ps = donde[1], corte.puntos
        i = next((i for i, p in enumerate(ps) if p[0] >= d), len(ps) - 1)
        a, b = ps[max(0, i - 1)], ps[i]
        f = (d - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0
        z = None if a[1] is None or b[1] is None else a[1] + (b[1] - a[1]) * f
        dentro = ', '.join(t.nombre for t in corte.tramos if t.ini <= d <= t.fin)
        self.lectura.setText('%sDistancia %s m   ·   Cota %s m%s' % (nombre, n(d, 1), n(z, 1), '   ·   ' + dentro if dentro else ''))
        t = QgsCoordinateTransform(QgsCoordinateReferenceSystem(corte.crs), self.canvas.mapSettings().destinationCrs(), QgsProject.instance())
        self.marca.setCenter(t.transform(QgsPointXY(a[2] + (b[2] - a[2]) * f, a[3] + (b[3] - a[3]) * f)))
        self.marca.show()

    # Exportación ----------------------------------------------------------
    def _al_dia(self):
        """Aplica los cambios que aún esperan, para que el archivo coincida con la vista."""
        if self.espera.isActive():
            self.actualizar()
        elif self.espera_lam.isActive():
            self.componer()
        return bool(self.laminas)

    def _base(self):
        letra = re.sub(r'[^\w-]', '_', self.letra.text().strip()) or 'A'
        return 'cortes_serie' if self.en_serie else 'corte_' + letra

    def _carpeta(self):
        return QFileDialog.getExistingDirectory(self, 'Carpeta de destino', QgsSettings().value('corte_territorial/carpeta', os.path.expanduser('~')))

    def _reemplazar(self, rutas):
        hay = [r for r in rutas if os.path.exists(r)]
        return not hay or QMessageBox.question(self, 'Corte Territorial', 'Ya existen %d archivos con ese nombre. ¿Reemplazarlos?' % len(hay)) == QMessageBox.StandardButton.Yes

    def _guardando(self, carpeta, accion):
        QgsSettings().setValue('corte_territorial/carpeta', carpeta)
        try:
            accion()
        except OSError as e:
            self._avisar('No se pudo guardar (¿el archivo está abierto en otro programa?): %s' % e)
            return
        self.iface.messageBar().pushMessage('Corte Territorial', 'Guardado en ' + carpeta, Qgis.MessageLevel.Success, 6)

    def _exportar(self, formatos):
        if not self._al_dia():
            return
        if len(formatos) > 1:
            carpeta = self._carpeta()
            if not carpeta:
                return
            ruta = os.path.join(carpeta, self._base())
            if not self._reemplazar(self.rutas(ruta, formatos)):
                return
        else:
            ext = 'dxf' if formatos[0] == 'dxfx' else formatos[0]
            inicio = os.path.join(QgsSettings().value('corte_territorial/carpeta', os.path.expanduser('~')), self._base() + '.' + ext)
            ruta, _ = QFileDialog.getSaveFileName(self, 'Guardar', inicio, '%s (*.%s)' % (ext.upper(), ext))
            if not ruta:
                return
            elegida = ruta
            ruta = os.path.splitext(ruta)[0] if ruta.lower().endswith('.' + ext) else ruta
            # El diálogo ya preguntó por el nombre elegido; faltan los que se derivan de él.
            if not self._reemplazar([r for r in self.rutas(ruta, formatos) if os.path.normpath(r) != os.path.normpath(elegida)]):
                return
        self._guardando(os.path.dirname(ruta), lambda: self.guardar(ruta, formatos))

    def rutas(self, ruta, formatos):
        salida = []
        for e in formatos:
            if e == 'csv':
                salida += [ruta + '_perfil.csv', ruta + '_areas.csv']
            elif e in ('svg', 'png') and len(self.laminas) > 1:
                salida += ['%s_%d.%s' % (ruta, i, e) for i in range(1, len(self.laminas) + 1)]
            else:
                salida.append(ruta + '.' + ('dxf' if e == 'dxfx' else e))
        return salida

    def _cortes(self):
        if self.serie:
            return [(i.rotulo, i.corte) for i in self.serie.incluidos()]
        letra = self.letra.text().strip() or 'A'
        return [("%s-%s'" % (letra, letra), self.corte)]

    def guardar(self, ruta, formatos):
        titulo = self.titulo.text().strip()
        for e in formatos:
            r = self.rutas(ruta, [e])
            if e == 'csv':
                datos.csv_perfil(self._cortes(), r[0])
                datos.csv_tramos(self._cortes(), r[1])
            elif e in ('dxf', 'dxfx'):
                cortes = [('%s · %s' % (titulo, t) if titulo else 'Corte territorial ' + t, c) for t, c in self._cortes()]
                datos.dxf(cortes, r[0], self.laminas[0].exageracion if e == 'dxfx' else 1)
            elif e == 'pdf':
                pdf(self.laminas, r[0])
            else:
                for lam, x in zip(self.laminas, r):
                    getattr(lam, e)(x)

    def _exportar_sueltos(self, ext):
        if not self._al_dia() or not self.serie:
            return
        carpeta = self._carpeta()
        if carpeta and self._reemplazar([os.path.join(carpeta, 'corte_%s.%s' % (i.letra, ext)) for i in self.serie.incluidos()]):
            self._guardando(carpeta, lambda: self.guardar_sueltos(carpeta, ext))

    def guardar_sueltos(self, carpeta, ext):
        for it in self.serie.incluidos():
            lam = self._sueltas()[id(it)]
            ruta = os.path.join(carpeta, 'corte_%s.%s' % (it.letra, ext))
            if ext == 'dxf':
                datos.dxf([(lam.titulo, it.corte)], ruta)
            else:
                getattr(lam, ext)(ruta)

    def capa_lineas(self):
        """Agrega al proyecto una capa temporal con las líneas incluidas."""
        if not self._al_dia() or not self.serie:
            return None
        capa = QgsVectorLayer('LineString?crs=%s&field=corte:string&field=longitud_m:double&field=area_cruzada_m:double' % self.cuad.crs.authid(),
                              'Líneas de corte', 'memory')
        nuevas = []
        for it in self.serie.incluidos():
            e = QgsFeature(capa.fields())
            e.setGeometry(QgsGeometry.fromPolylineXY(list(it.linea)))
            e.setAttributes([it.rotulo, round(it.corte.longitud, 2), round(it.corte.cruzado(), 2)])
            nuevas.append(e)
        capa.dataProvider().addFeatures(nuevas)
        capa.updateExtents()
        QgsProject.instance().addMapLayer(capa)
        self.iface.messageBar().pushMessage('Corte Territorial', 'Se agregó la capa temporal «Líneas de corte». Guárdala si quieres conservarla.', Qgis.MessageLevel.Info, 8)
        return capa

    # Guardar y abrir --------------------------------------------------------
    def config(self, ruta):
        """Todo lo necesario para rehacer el corte, sin los resultados."""
        def capas(lista):
            salida = []
            for c in lista.config():
                capa = c.pop('capa')
                c['capa'] = dict(archivo.referencia(capa, ruta), clase='vector')
                c['ids'] = sorted(capa.selectedFeatureIds()) if c['seleccion'] else []
                salida.append(c)
            return salida
        xy = lambda pts: [[p.x(), p.y()] for p in pts]
        if not self.en_serie:
            trazo = {'tipo': 'linea', 'crs': archivo.crs_a_texto(self.crs), 'puntos': xy(self.linea.asPolyline())}
        elif self.cuad.e:
            trazo = {'tipo': 'cuadrante', 'crs': archivo.crs_a_texto(self.cuad.crs), 'puntos': xy(self.cuad.e),
                     'lado': max(0, self.lado.currentIndex()), 'distancia': self.distancia.value()}
        else:
            trazo = {'tipo': 'lineas', 'crs': archivo.crs_a_texto(self.cuad.crs), 'lineas': [xy(l) for l in self.cuad.l],
                     'letras': self.cuad.letras, 'capa': self.cuad.capa}
        if self.en_serie:
            trazo.update(invertida=self.invertida, excluidas=sorted(self.excluidas), omitir=self.omitir.isChecked(), renombrar=self.renombrar.isChecked())
        dem = self.dem.currentLayer()
        return {'trazo': trazo, 'dem': dict(archivo.referencia(dem, ruta), clase='raster') if dem else None, 'banda': self.banda_dem.value(),
                'areas': capas(self.areas), 'referencias': capas(self.refs),
                'lamina': {'titulo': self.titulo.text(), 'letra': self.letra.text(), 'fuente': self.fuente.text(), 'tamano': self.tamano.currentText(),
                           'escala': self.escala.value(), 'exageracion': self.ev.value(), 'por_pagina': self.por_pagina.value(),
                           'plano': self.con_plano.isChecked(), 'tabla': self.con_tabla.isChecked(), 'plano_un_corte': self.con_plano.isChecked()}}

    def _estado(self):
        """Texto para saber si algo cambió desde que se guardó o abrió."""
        if not (self.cuad if self.en_serie else self.linea):
            return None
        return json.dumps(self.config(''), sort_keys=True)

    def _ruta_guardados(self):
        carpeta = QgsSettings().value('corte_territorial/carpeta', os.path.expanduser('~'))
        return QgsSettings().value('corte_territorial/archivo', os.path.join(carpeta, 'cortes_guardados.gpkg'))

    def guardar_corte(self):
        if not self._al_dia():
            return
        # Un archivo existente no se reemplaza: el corte se agrega a él.
        ruta, _ = QFileDialog.getSaveFileName(self, 'Guardar corte. Si el archivo ya existe, el corte se agrega', self._ruta_guardados(),
                                              'GeoPackage (*.gpkg)', options=QFileDialog.Option.DontConfirmOverwrite)
        if not ruta:
            return
        if not ruta.lower().endswith('.gpkg'):
            ruta += '.gpkg'
        try:
            usados = archivo.nombres(ruta)
        except nucleo.ErrorCorte as e:
            self._avisar(str(e))
            return
        inc = [t for t, _ in self._cortes()]
        nombre = self.guardado or self.titulo.text().strip() or ('Cortes %s a %s' % (inc[0], inc[-1]) if len(inc) > 1 else 'Corte ' + inc[0])
        while True:
            nombre, ok = QInputDialog.getText(self, 'Guardar corte', 'Nombre del corte:', text=nombre)
            nombre = nombre.strip()
            if not ok or not nombre:
                return
            if nombre not in usados or QMessageBox.question(
                    self, 'Guardar corte', 'Ya hay un corte llamado «%s» en este archivo. ¿Reemplazarlo?' % nombre) == QMessageBox.StandardButton.Yes:
                break
        self.guardar_en(ruta, nombre)

    def guardar_en(self, ruta, nombre):
        if self.serie:
            lineas = [(i.rotulo if i.letra else None, list(i.linea), round(i.corte.longitud, 2) if i.corte else None, round(i.corte.cruzado(), 2) if i.corte else None,
                       bool(i.corte and i.incluido)) for i in self.serie.items]
            crs, cuad = self.cuad.crs, self.cuad.e
            cuantos = len(self.serie.incluidos())
            contenido = 'Serie de %d corte%s' % (cuantos, '' if cuantos == 1 else 's')
        else:
            t, c = self._cortes()[0]
            crs, cuad, contenido = QgsCoordinateReferenceSystem(c.crs), None, 'Un corte'
            g = QgsGeometry(self.linea)
            g.transform(QgsCoordinateTransform(self.crs, crs, QgsProject.instance()))
            lineas = [(t, g.asPolyline(), round(c.longitud, 2), round(c.cruzado(), 2), True)]
        try:
            archivo.guardar(ruta, nombre, contenido, self.dem.currentLayer().name(), self.config(ruta), crs, lineas, cuad,
                            self.distancia.value() if cuad else None)
        except nucleo.ErrorCorte as e:
            self._avisar(str(e))
            return False
        self.guardado, self.limpio = nombre, self._estado()
        QgsSettings().setValue('corte_territorial/archivo', ruta)
        for capa in QgsProject.instance().mapLayers().values():
            if isinstance(capa, QgsVectorLayer) and os.path.normcase(os.path.normpath(capa.source().split('|')[0])) == os.path.normcase(os.path.normpath(ruta)):
                capa.reload()
                capa.triggerRepaint()
        self.iface.messageBar().pushMessage('Corte Territorial', '«%s» guardado en %s' % (nombre, ruta), Qgis.MessageLevel.Success, 6)
        return True

    def abrir_corte(self):
        ruta, _ = QFileDialog.getOpenFileName(self, 'Abrir corte guardado', self._ruta_guardados(), 'GeoPackage (*.gpkg)')
        if not ruta:
            return
        try:
            filas = archivo.listar(ruta)
        except nucleo.ErrorCorte as e:
            self._avisar(str(e))
            return
        if not filas:
            self._avisar('El archivo no tiene cortes guardados.')
            return
        d = Elegir(self, ruta, filas)
        if d.exec() != QDialog.DialogCode.Accepted or not d.nombre():
            return
        estado = self._estado()
        if estado and estado != self.limpio and QMessageBox.question(
                self, 'Abrir corte guardado', 'El corte actual tiene cambios sin guardar y se reemplazará. ¿Continuar?') != QMessageBox.StandardButton.Yes:
            return
        self.abrir_de(ruta, d.nombre())

    def _preguntar_carga(self, faltan):
        lista = '\n'.join('• %s\n   %s' % (r['nombre'], r['archivo']) for r in faltan)
        return QMessageBox.question(self, 'Abrir corte guardado', 'Estas capas no están en el proyecto. ¿Agregarlas desde su archivo?\n\n' + lista) == QMessageBox.StandardButton.Yes

    def abrir_de(self, ruta, nombre):
        """Restaura un corte guardado. Los perfiles se vuelven a calcular con el DEM actual."""
        try:
            c = archivo.leer(ruta, nombre)
            t = c['trazo']
            crs = archivo.crs_de_texto(t['crs'])
            puntos = lambda l: [QgsPointXY(float(x), float(y)) for x, y in l]
            linea = cuad = None
            if t['tipo'] == 'linea':
                linea = QgsGeometry.fromPolylineXY(puntos(t['puntos']))
            elif t['tipo'] == 'cuadrante':
                cuad = serie.Cuadrante(puntos(t['puntos']), crs)
            else:
                cuad = serie.Lineas([puntos(l) for l in t['lineas']], crs, t['letras'], t['capa'])
            lam, filas = c['lamina'], [(self.areas, f) for f in c['areas']] + [(self.refs, f) for f in c['referencias']]
            refs = ([c['dem']] if c['dem'] else []) + [f['capa'] for _, f in filas]
            hallada = {r['id']: archivo.en_proyecto(r) for r in refs}
        except nucleo.ErrorCorte as e:
            self._avisar(str(e))
            return False
        except (KeyError, TypeError, ValueError, AttributeError):
            self._avisar('El corte «%s» está dañado y no se puede abrir.' % nombre)
            return False
        faltan = list({r['id']: r for r in refs if not hallada[r['id']] and r.get('archivo')}.values())
        if faltan and self._preguntar_carga(faltan):
            for r in faltan:
                hallada[r['id']] = archivo.cargar(r, ruta)

        # Se vacía el trazo para que los cambios de abajo no disparen cálculos intermedios.
        if self.canvas.mapTool() in (self.lapiz, self.herr):
            self.canvas.unsetMapTool(self.canvas.mapTool())
        self.linea = self.cuad = None
        self.banda.reset(LINEA)
        (self.b_uno if linea else self.b_serie).setChecked(True)
        for lista in (self.areas, self.refs):
            for f in list(lista.filas):
                lista._quitar(f)
        for lista, f in filas:
            capa = hallada[f['capa']['id']]
            if not capa:
                continue
            fila = lista.agregar()
            fila.capa.setLayer(capa)
            fila.rotulo.setText(f['rotulo'])
            fila.campo.setField(f['campo'] if capa.fields().lookupField(f['campo']) >= 0 else '')
            fila.color.setColor(QColor(f['color']))
            fila.simb.setChecked(f['simbologia'])
            if f['seleccion'] and f['ids']:
                capa.selectByIds(f['ids'])
            fila.sel.setChecked(f['seleccion'])
        dem = hallada[c['dem']['id']] if c['dem'] else None
        self.falta_dem = '' if dem else c['dem']['nombre'] if c['dem'] else ''
        self.dem.setLayer(dem)
        self.banda_dem.setValue(c['banda'])
        for w, k in ((self.titulo, 'titulo'), (self.letra, 'letra'), (self.fuente, 'fuente')):
            w.setText(lam[k])
        self.tamano.setCurrentText(lam['tamano'])
        for w, k in ((self.escala, 'escala'), (self.ev, 'exageracion'), (self.por_pagina, 'por_pagina')):
            w.setValue(lam[k])
        # Antes de la versión 0.5 la lámina de un solo corte no tenía plano.
        self.con_plano.setChecked(lam.get('plano_un_corte', False) if linea else lam['plano'])
        self.con_tabla.setChecked(lam['tabla'])
        self.ampliado, self.pagina = None, 0
        if linea:
            self.linea, self.crs = linea, crs
        else:
            self.cuad, self.invertida, self.excluidas = cuad, t['invertida'], set(t['excluidas'])
            self.omitir.setChecked(t['omitir'])
            # Los cortes de la versión 0.4.0 conservan sus letras.
            self._conservar = False
            self.renombrar.setChecked(t.get('renombrar', False))
            if cuad.e:
                self._sin_senal(self.distancia, lambda: self.distancia.setValue(t['distancia']))
                self._sin_senal(self.lado, lambda: self._llenar_lados(t['lado']))
                self._sin_senal(self.giro, lambda: self.giro.setValue(cuad.giro()))
            else:
                self._sin_senal(self.lado, self.lado.clear)
        self._redibujar()
        self.actualizar()
        self._encuadrar(linea.boundingBox() if linea else cuad.poligono().boundingBox(), crs)
        self.guardado, self.limpio = nombre, self._estado()
        QgsSettings().setValue('corte_territorial/archivo', ruta)
        perdidas = [f['capa']['nombre'] for _, f in filas if not hallada[f['capa']['id']]]
        if perdidas:
            self._avisar('No se encontraron estas capas y el corte se abrió sin ellas: %s.' % ', '.join(perdidas))
        else:
            self.iface.messageBar().pushMessage('Corte Territorial', '«%s» abierto. Los perfiles se recalcularon con el DEM actual.' % nombre
                                                if self.laminas else '«%s» abierto.' % nombre, Qgis.MessageLevel.Info, 6)
        return True

    def _encuadrar(self, caja, crs):
        caja = QgsCoordinateTransform(crs, self.canvas.mapSettings().destinationCrs(), QgsProject.instance()).transformBoundingBox(QgsRectangle(caja))
        caja.scale(1.4)
        self.canvas.setExtent(caja)
        self.canvas.refresh()

    def _avisar(self, texto):
        self.iface.messageBar().pushMessage('Corte Territorial', texto, Qgis.MessageLevel.Warning, 8)

    def cerrar(self):
        """Quita del mapa todo lo que el plugin dibujó."""
        self.espera.stop()
        self.espera_lam.stop()
        if self.canvas.mapTool() in (self.lapiz, self.herr):
            self.canvas.unsetMapTool(self.canvas.mapTool())
        self.canvas.destinationCrsChanged.disconnect(self._redibujar)
        for x in (self.banda, self.marca, self.dibujo, self.dibujo_uno):
            self.canvas.scene().removeItem(x)
