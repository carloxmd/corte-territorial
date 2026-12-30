"""Corte Territorial: cortes de terreno desde un DEM con áreas marcadas."""


def classFactory(iface):
    from .plugin import CorteTerritorial
    return CorteTerritorial(iface)
