"""Pruebas con superficies de resultado conocido. Uso: python test_corte.py [carpeta_salida]"""
import math, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem as CRS, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY,
                       QgsProject, QgsRasterLayer, QgsVectorLayer)
from corte_territorial import archivo, nucleo, plano as ubic, serie
from corte_territorial.lamina import Lamina
gdal.UseExceptions()
app = QgsApplication.instance() or QgsApplication([], True); app.initQgis()
TMP = sys.argv.pop(1) if len(sys.argv) > 1 and not sys.argv[1].startswith('-') else tempfile.mkdtemp()
os.makedirs(TMP, exist_ok=True)
UTM, GEO = CRS('EPSG:32718'), CRS('EPSG:4326')
CTX = QgsProject.instance()
E0, N0 = 280000, 8670000

def raster(nombre, f, epsg=32718, x0=E0, y1=N0 + 1500, paso=30, nx=100, ny=50, hueco=None):
    ruta = os.path.join(TMP, nombre + '.tif')
    ds = gdal.GetDriverByName('GTiff').Create(ruta, nx, ny, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((x0, paso, 0, y1, 0, -paso))
    s = osr.SpatialReference(); s.ImportFromEPSG(epsg); s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER); ds.SetProjection(s.ExportToWkt())
    X, Y = np.meshgrid(x0 + (np.arange(nx) + .5) * paso, y1 - (np.arange(ny) + .5) * paso)
    a = f(X, Y).astype('float32')
    if hueco: a[:, hueco[0]:hueco[1]] = -9999
    b = ds.GetRasterBand(1); b.SetNoDataValue(-9999); b.WriteArray(a); ds = None
    return QgsRasterLayer(ruta, nombre)

def capa(tipo, geoms, epsg=32718, nombre='predio'):
    c = QgsVectorLayer('%s?crs=EPSG:%d&field=nom:string' % (tipo, epsg), nombre, 'memory')
    fs = []
    for w, t in geoms:
        f = QgsFeature(c.fields()); f.setAttribute('nom', t); f.setGeometry(QgsGeometry.fromWkt(w)); fs.append(f)
    c.dataProvider().addFeatures(fs); c.updateExtents()
    return c
cfg = lambda c, **k: dict({'capa': c, 'campo': 'nom', 'color': '#c41e3a'}, **k)
P = lambda *v: 'Polygon((' + ','.join('%f %f' % (E0 + x, N0 + y) for x, y in v) + '))'
L = lambda *v: QgsGeometry.fromWkt('LineString(' + ','.join('%f %f' % (E0 + x, N0 + y) for x, y in v) + ')')
plano = raster('inclinado', lambda X, Y: 100 + (X - E0) * .1 + (Y - N0) * .05)
rect = P((500, 100), (900, 100), (900, 900), (500, 900), (500, 100))
calc = lambda g, dem=plano, a=(), r=(), crs=UTM: nucleo.calcular(g, crs, dem, CTX, a, r)

class Pruebas(unittest.TestCase):
    def test_plano_inclinado(self):
        c = calc(L((100, 500), (1100, 500)), a=[cfg(capa('Polygon', [(rect, 'Predio')]))])
        self.assertAlmostEqual(c.longitud, 1000, 4); self.assertAlmostEqual(c.celda, 30, 4)
        for d, z, x, y in c.puntos: self.assertAlmostEqual(z, 100 + (100 + d) * .1 + 25, 3)
        t, = c.tramos
        self.assertAlmostEqual(t.ini, 400, 3); self.assertAlmostEqual(t.fin, 800, 3)
        self.assertAlmostEqual(t.desnivel, 40, 3); self.assertAlmostEqual(t.pendiente, 10, 3)
        self.assertEqual(c.rumbos, ('O', 'E'))
    def test_quebrada_dentro(self):
        c = calc(L((100, 500), (700, 500), (700, 1100)), a=[cfg(capa('Polygon', [(rect, 'P')]))])
        t, = c.tramos; self.assertAlmostEqual(t.ini, 400, 3); self.assertAlmostEqual(t.fin, 1000, 3)
    def test_concavo(self):
        u = P((300, 100), (900, 100), (900, 800), (700, 800), (700, 300), (500, 300), (500, 800), (300, 800), (300, 100))
        c = calc(L((100, 500), (1100, 500)), a=[cfg(capa('Polygon', [(u, 'U')]))])
        self.assertEqual([(round(t.ini), round(t.fin)) for t in c.tramos], [(200, 400), (600, 800)])
    def test_hueco_del_poligono(self):
        w = rect[:-1] + ',(' + ','.join('%f %f' % (E0 + x, N0 + y) for x, y in ((600, 400), (700, 400), (700, 600), (600, 600), (600, 400))) + '))'
        c = calc(L((100, 500), (1100, 500)), a=[cfg(capa('Polygon', [(w, 'H')]))])
        self.assertEqual([(round(t.ini), round(t.fin)) for t in c.tramos], [(400, 500), (600, 800)])
    def test_no_toca_y_empieza_dentro(self):
        a = [cfg(capa('Polygon', [(rect, 'P')]))]
        c = calc(L((100, 1200), (1100, 1200)), a=a); self.assertFalse(c.tramos); self.assertTrue(c.avisos)
        t, = calc(L((600, 500), (1100, 500)), a=a).tramos; self.assertAlmostEqual(t.ini, 0, 4); self.assertAlmostEqual(t.fin, 300, 3)
    def test_perimetro_como_linea(self):
        w = rect.replace('Polygon((', 'LineString(').replace('))', ')')
        t, = calc(L((100, 500), (1100, 500)), a=[cfg(capa('LineString', [(w, 'P')]))]).tramos
        self.assertAlmostEqual(t.longitud, 400, 3)
        c = calc(L((100, 500), (1100, 500)), a=[cfg(capa('LineString', [('LineString(%f %f,%f %f)' % (E0 + 500, N0, E0 + 500, N0 + 900), 'x')]))])
        self.assertFalse(c.tramos); self.assertTrue(any('abierta' in x for x in c.avisos))
    def test_dem_en_grados(self):
        # Mismo plano, pero en un DEM geográfico de 1 segundo de arco; la línea y el predio también en grados.
        ida, vta = QgsCoordinateTransform(UTM, GEO, CTX), QgsCoordinateTransform(GEO, UTM, CTX)
        from qgis.core import QgsPointXY
        o = ida.transform(QgsPointXY(E0 - 100, N0 + 1500))
        def f(X, Y):
            z = np.empty(X.shape)
            for i in np.ndindex(X.shape):
                q = vta.transform(QgsPointXY(X[i], Y[i])); z[i] = 100 + (q.x() - E0) * .1 + (q.y() - N0) * .05
            return z
        dem = raster('grados', f, 4326, o.x(), o.y(), 1 / 3600, 60, 60)
        g = L((100, 500), (1100, 500)); g.transform(ida)
        pol = QgsGeometry.fromWkt(rect); pol.transform(ida)
        c = calc(g, dem, [cfg(capa('Polygon', [(pol.asWkt(12), 'P')], 4326))], crs=GEO)
        self.assertEqual(c.crs, 'EPSG:32718'); self.assertAlmostEqual(c.longitud, 1000, 2)
        t, = c.tramos; self.assertAlmostEqual(t.ini, 400, 1); self.assertAlmostEqual(t.longitud, 400, 1); self.assertAlmostEqual(t.desnivel, 40, 1)
        self.assertTrue(29 < c.celda < 31.5)
    def test_vacios_y_fuera(self):
        dem = raster('hueco', lambda X, Y: X * 0 + 50, hueco=(20, 23))
        c = calc(L((100, 500), (1100, 500)), dem, [cfg(capa('Polygon', [(rect, 'P')]))])
        self.assertTrue(any(p[1] is None for p in c.puntos)); self.assertTrue(c.tramos[0].vacios)
        Lamina(c).svg(os.path.join(TMP, 'vacios.svg'))
        with self.assertRaises(nucleo.ErrorCorte): calc(L((90000, 0), (91000, 0)))
    def test_superpuestas_y_cruces(self):
        otra = P((700, 100), (1000, 100), (1000, 900), (700, 900), (700, 100))
        via = 'LineString(%f %f,%f %f)' % (E0 + 300, N0, E0 + 300, N0 + 900)
        c = calc(L((100, 500), (1100, 500)), a=[cfg(capa('Polygon', [(rect, 'A')])), cfg(capa('Polygon', [(otra, 'B')], nombre='zona'))],
                 r=[cfg(capa('LineString', [(via, 'Vía')], nombre='vias'))])
        self.assertEqual([t.nivel for t in c.tramos], [0, 1]); self.assertAlmostEqual(c.cruces[0].d, 200, 3)
    def test_comparacion_gdal(self):
        # Superficie irregular: las cotas deben coincidir con la interpolación bilineal de GDAL.
        dem = raster('ondas', lambda X, Y: 300 + 40 * np.sin((X - E0) / 170) * np.cos((Y - N0) / 130))
        c = calc(L((130, 210), (2400, 1190)), dem)
        ds = gdal.Open(dem.source()); v = gdal.Warp('', ds, format='MEM', xRes=1, yRes=1, resampleAlg='bilinear', outputBounds=(E0, N0, E0 + 2500, N0 + 1300)).ReadAsArray()
        dif = [abs(z - v[int(N0 + 1300 - y), int(x - E0)]) for d, z, x, y in c.puntos]
        self.assertLess(max(dif), .45)   # GDAL leído a 1 m: hasta 0.5 m de desfase por pendiente máx. ~0.35
        self.assertLess(sum(dif) / len(dif), .12)

C = QgsPointXY
def cuadrante(x=100, y=200, w=1000, h=600, giro=0):
    q = serie.Cuadrante.de_tres_puntos(C(E0 + x, N0 + y + h), C(E0 + x + w, N0 + y + h), C(E0 + x + 5, N0 + y), UTM)
    return q.girado(giro) if giro else q

class Serie(unittest.TestCase):
    def test_nombres(self):
        self.assertEqual(serie.nombres('y', 4), ['Y', 'Z', 'AA', 'AB']); self.assertEqual(serie.nombres('9', 2), ['9', '10'])
    def test_lineas_paralelas(self):
        q = cuadrante(); self.assertEqual(q.lados(), ['Norte', 'Este', 'Sur', 'Oeste'])
        l = q.lineas(0, 100); self.assertEqual(len(l), 7)
        for i, (a, b) in enumerate(l):
            self.assertAlmostEqual(a.y(), N0 + 800 - 100 * i, 6); self.assertLess(a.x(), b.x()); self.assertAlmostEqual(a.distance(b), 1000, 6)
        self.assertAlmostEqual(q.lineas(2, 100)[0][0].y(), N0 + 200, 6)
        v = q.lineas(3, 250); self.assertEqual(len(v), 5); self.assertAlmostEqual(v[0][0].x(), E0 + 100, 6); self.assertGreater(v[0][0].y(), v[0][1].y())
        self.assertGreater(q.lineas(0, 100, True)[0][0].x(), q.lineas(0, 100, True)[0][1].x())
        self.assertEqual(len(q.lineas(0, 170)), 4)
        with self.assertRaises(nucleo.ErrorCorte): q.lineas(0, 5)
    def test_mover_girar_esquina(self):
        q = cuadrante(); g = q.girado(30); self.assertAlmostEqual(g.giro(), 30, 6); self.assertAlmostEqual(g.fondo(0), 600, 6)
        self.assertAlmostEqual(g.centro().distance(q.centro()), 0, 6); self.assertAlmostEqual(g.girado(-30).e[2].distance(q.e[2]), 0, 6)
        for a, b in zip(g.lineas(0, 100), g.lineas(0, 100)[1:]): self.assertAlmostEqual(QgsGeometry.fromPolylineXY(list(a)).distance(QgsGeometry.fromPolylineXY(list(b))), 100, 5)
        for base in (q, g):
            for i in range(4):
                fijo = base.e[(i + 2) % 4]; m = base.movido(0, 0).e[i]; m = C(m.x() + (m.x() - fijo.x()) * .1, m.y() + (m.y() - fijo.y()) * .1)
                r = base.con_esquina(i, m); self.assertAlmostEqual(r.e[i].distance(m), 0, 6); self.assertAlmostEqual(r.e[(i + 2) % 4].distance(fijo), 0, 6)
                self.assertAlmostEqual(r.giro(), base.giro(), 6); self.assertAlmostEqual(r.fondo(0), 660, 5)
        self.assertGreaterEqual(q.con_esquina(0, C(E0 + 9999, N0 - 9999)).fondo(0), 5)
    def test_serie_en_plano(self):
        # Cada corte sobre el plano inclinado tiene solución exacta.
        s = serie.calcular(cuadrante(), 0, 100, plano, CTX, [cfg(capa('Polygon', [(rect, 'P')]))])
        self.assertEqual([i.rotulo for i in s.items][::6], ["A-A'", "G-G'"])
        for i, it in enumerate(s.items):
            for d, z, x, y in it.corte.puntos: self.assertAlmostEqual(z, 100 + (100 + d) * .1 + (800 - 100 * i) * .05, 3)
            t, = it.corte.tramos; self.assertAlmostEqual(t.longitud, 400, 3); self.assertAlmostEqual(t.pendiente, 10, 3)
        self.assertTrue(s.curvas)
        ps = serie.paginas(s); self.assertEqual(sum(len(p.items) for p in ps), 7); self.assertEqual(len({(p.escala, p.exageracion, p.p.z0) for p in ps}), 1)
        ps = serie.paginas(s, por_pagina=3); self.assertEqual([len(p.items) for p in ps], [3, 3, 1])
    def test_niveles_comunes(self):
        predio = P((500, 550), (700, 550), (700, 820), (500, 820), (500, 550)); zona = P((300, 100), (900, 100), (900, 900), (300, 900), (300, 100))
        s = serie.calcular(cuadrante(), 0, 100, plano, CTX, [cfg(capa('Polygon', [(predio, 'predio')])), cfg(capa('Polygon', [(zona, 'zona')], nombre='z'))])
        self.assertEqual({(t.nombre, t.nivel) for i in s.items for t in i.corte.tramos}, {('predio', 0), ('zona', 1)})
        self.assertAlmostEqual(s.items[0].corte.cruzado(), 600, 3)
    def test_sentido(self):
        P2 = lambda *q: [QgsPointXY(*p) for p in q]
        for q, t in (((0, 0), (9, 1)), 'norte'), (((9, 1), (0, 0)), 'sur'), (((0, 0), (0, 9)), 'oeste'), (((0, 9), (0, 0)), 'este'), (((0, 0), (9, -9)), 'noreste'):
            self.assertEqual(ubic.vista([P2(*q)]), 'Vista hacia el ' + t)
        self.assertEqual(ubic.vista([P2((0, 0), (9, 0), (9, 9))]), 'Vista variable')
        self.assertEqual(ubic.vista([P2((0, 0), (9, 0)), P2((9, 5), (0, 5))]), 'Vista variable')
        (a, ua, va), (b, ub, vb) = ubic.extremos([(0, 0), (0, 0), (10, 0)])      # pantalla: Y hacia abajo
        self.assertEqual((a, ua[0], va[1], ub[0], vb[1]), ((0, 0), -1, -1, 1, -1))
        l = L((100, 500), (900, 500)); c = nucleo.calcular(l, UTM, plano, CTX, [])
        u = serie.de_un_corte(l, UTM, c, plano, CTX); con, sin = Lamina(c, ubicacion=u), Lamina(c)
        self.assertGreater(con.x_ini, sin.x_ini); self.assertGreaterEqual(con.escala, sin.escala)
        self.assertTrue(any(e[1] == 'Plano' for e in con.elementos)); self.assertFalse(any(e[1] == 'Plano' for e in sin.elementos))
    def test_nombrar(self):
        s = serie.calcular(cuadrante(), 0, 100, plano, CTX); s.items[0].incluido = s.items[3].incluido = False
        s.nombrar('A', True); self.assertEqual([i.letra for i in s.items], ['', 'A', 'B', '', 'C', 'D', 'E'])
        self.assertEqual(serie.paginas(s)[0].titulo, "Cortes en serie A-A' a E-E'"); self.assertEqual(len(serie.laminas_sueltas(s, 'A3', '', None, None, '')), 7)
        s.nombrar('5', True); self.assertEqual(s.items[1].rotulo, "5-5'")
        s.nombrar('A', False); self.assertEqual([i.letra for i in s.items], list('ABCDEFG'))
    def test_lineas_de_capa(self):
        q = cuadrante(); pares = q.lineas(0, 100)
        ent = [(QgsGeometry.fromPolylineXY(list(p)), "%s-%s'" % (l, l)) for p, l in zip(pares, 'CDEFGHI')]
        s1 = serie.calcular(q, 0, 100, plano, CTX); l = serie.Lineas.de_entidades(ent, q.crs, CTX)
        s2 = serie.calcular(l, 0, 0, plano, CTX)
        self.assertEqual((s2.distancia, [i.letra for i in s2.items]), (100, list('CDEFGHI')))
        for a, b in zip(s1.items, s2.items): self.assertAlmostEqual(a.corte.puntos[-1][1], b.corte.puntos[-1][1], 6)
        self.assertTrue(serie.paginas(s2))
        ent[1] = (ent[1][0], "C-C'"); self.assertIsNone(serie.Lineas.de_entidades(ent, q.crs, CTX).letras)
        una = serie.Lineas.de_entidades([(L((100, 500), (400, 520), (700, 480)), None)], q.crs, CTX)
        s3 = serie.calcular(una, 0, 0, plano, CTX); self.assertIsNone(s3.distancia); self.assertTrue(serie.paginas(s3))
        with self.assertRaises(nucleo.ErrorCorte): serie.Lineas.de_entidades(ent * 20, q.crs, CTX)
    def test_archivo(self):
        import json, shutil
        from osgeo import ogr
        r = os.path.join(tempfile.mkdtemp(), 'ñandú cortes.gpkg'); q = cuadrante(); lin = [("A-A'", list(p), 10.5, None, True) for p in q.lineas(0, 100)]
        def g(n, k, crs=q.crs, l=lin): archivo.guardar(r, n, 'Serie', 'dem', {'k': k}, crs, l, q.e if crs == q.crs else None, 100)
        g("O'Higgins", 1); g('b', 2); g("O'Higgins", 3)
        self.assertEqual(sorted(x['nombre'] for x in archivo.listar(r)), ["O'Higgins", 'b']); self.assertEqual(archivo.leer(r, "O'Higgins")['k'], 3)
        v = QgsVectorLayer(r + '|layername=lineas_de_corte', 'l', 'ogr'); self.assertEqual(v.featureCount(), 14); self.assertEqual(v.crs().authid(), 'EPSG:32718')
        g('con el archivo abierto en QGIS', 1); del v
        g('geo', 1, GEO, [('A', [QgsPointXY(-76.9, -12), QgsPointXY(-76.8, -12)], 1, 1, True)])
        v = QgsVectorLayer(r + '|layername=lineas_de_corte', 'l', 'ogr'); v.setSubsetString("nombre='geo'")
        self.assertAlmostEqual(next(v.getFeatures()).geometry().length(), 10880, delta=30); del v
        otro = r + '2.gpkg'; d = ogr.GetDriverByName('GPKG').CreateDataSource(otro); d.CreateLayer('lineas_de_corte'); del d
        with self.assertRaises(nucleo.ErrorCorte): archivo.guardar(otro, 'x', '', '', {}, q.crs, lin)
        with self.assertRaises(nucleo.ErrorCorte): archivo.listar(otro)
        d = ogr.Open(otro); self.assertEqual(d.GetLayerCount(), 1); del d
        malo = r + '3.gpkg'; open(malo, 'w').write('hola')
        for f in (lambda: archivo.listar(malo), lambda: archivo.guardar(malo, 'x', '', '', {}, q.crs, lin), lambda: archivo.leer(r, 'zz'), lambda: archivo.guardar('/no/existe/a.gpkg', 'x', '', '', {}, q.crs, lin)):
            with self.assertRaises(nucleo.ErrorCorte): f()
        self.assertEqual(open(malo).read(), 'hola')
    def test_fuera_del_dem(self):
        s = serie.calcular(cuadrante(y=1200, h=600), 0, 200, plano, CTX)
        self.assertIsNone(s.items[0].corte); self.assertTrue(s.items[-1].corte); self.assertTrue(any('Fuera del DEM' in a for a in s.avisos))
        self.assertTrue(serie.paginas(s))
        with self.assertRaises(nucleo.ErrorCorte): serie.calcular(cuadrante(y=90000), 0, 200, plano, CTX)

if __name__ == '__main__': unittest.main()
