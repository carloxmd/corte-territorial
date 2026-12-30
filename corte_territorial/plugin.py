"""Punto de entrada: botón, menú y panel."""
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction


class CorteTerritorial:
    def __init__(self, iface):
        self.iface = iface
        self.panel = None
        self.accion = None

    def initGui(self):
        icono = QIcon(os.path.join(os.path.dirname(__file__), 'icono.svg'))
        self.accion = QAction(icono, 'Corte Territorial', self.iface.mainWindow())
        self.accion.setCheckable(True)
        self.accion.triggered.connect(self.alternar)
        self.iface.addToolBarIcon(self.accion)
        self.iface.addPluginToMenu('Corte Territorial', self.accion)

    def alternar(self, ver):
        if self.panel is None:
            from .panel import Panel
            self.panel = Panel(self.iface)
            self.panel.visibilityChanged.connect(self.accion.setChecked)
            self.iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.panel)
        self.panel.setUserVisible(ver)

    def unload(self):
        self.iface.removeToolBarIcon(self.accion)
        self.iface.removePluginMenu('Corte Territorial', self.accion)
        if self.panel:
            self.panel.cerrar()
            self.iface.removeDockWidget(self.panel)
            self.panel.deleteLater()
            self.panel = None
