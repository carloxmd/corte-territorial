"""Salidas de datos: tablas CSV y dibujo DXF en metros."""
import csv
import math
import re
import unicodedata

from .lamina import n


def csv_perfil(cortes, ruta):
    """cortes: [(nombre, Corte)]"""
    with open(ruta, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['corte', 'distancia_m', 'cota_m', 'este', 'norte', 'area_cruzada'])
        for nombre, corte in cortes:
            for d, z, x, y in corte.puntos:
                dentro = '; '.join(t.nombre for t in corte.tramos if t.ini <= d <= t.fin)
                w.writerow([nombre, '%.2f' % d, '' if z is None else '%.2f' % z, '%.2f' % x, '%.2f' % y, dentro])


def csv_tramos(cortes, ruta):
    v = lambda x: '' if x is None else '%.2f' % x
    with open(ruta, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['corte', 'n', 'capa', 'area_cruzada', 'inicio_m', 'fin_m', 'longitud_m', 'cota_inicio_m', 'cota_fin_m', 'cota_min_m',
                    'cota_max_m', 'desnivel_m', 'pendiente_media_pct', 'celdas_dem', 'tiene_vacios'])
        for nombre, corte in cortes:
            for t in corte.tramos:
                w.writerow([nombre, t.num, t.capa, t.nombre] + [v(x) for x in (t.ini, t.fin, t.longitud, t.z_ini, t.z_fin, t.z_min, t.z_max,
                           t.desnivel, t.pendiente)] + ['%.1f' % t.celdas, 'sí' if t.vacios else 'no'])


def _capa(nombre):
    s = unicodedata.normalize('NFKD', nombre).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Za-z0-9_-]+', '_', s).strip('_').upper()[:24] or 'AREA'


def _texto(s):
    """DXF R12 es ASCII: los demás caracteres van como \\U+XXXX, que AutoCAD interpreta."""
    return ''.join(ch if 31 < ord(ch) < 127 else '\\U+%04X' % ord(ch) for ch in s)


def dxf(cortes, ruta, exageracion=1):
    """cortes: [(título, Corte)]. X = distancia, Y = cota (por la exageración), en metros. Formato R12.

    El primer corte conserva Y = cota; los demás bajan un múltiplo redondo, anotado en el dibujo.
    """
    ent, capas = [], {'CT_TERRENO': 7, 'CT_EJES': 8, 'CT_TEXTOS': 7, 'CT_LIMITES': 1, 'CT_REFERENCIAS': 5}
    k = exageracion
    zs = [z for _, c in cortes for z in c.cotas()]
    h = max(c.longitud for _, c in cortes) / 110
    niveles = max((t.nivel for _, c in cortes for t in c.tramos), default=0)
    paso = math.ceil(((max(zs) - min(zs)) * 1.15 * k + h * (45 + 4 * niveles)) / 50) * 50
    for i, (titulo, corte) in enumerate(cortes):
        _dxf_corte(ent, capas, corte, titulo, k, h, -i * paso)

    tabla = '\n'.join('0\nLAYER\n2\n%s\n70\n0\n62\n%d\n6\nCONTINUOUS' % c for c in capas.items())
    with open(ruta, 'w', encoding='ascii', newline='\r\n') as f:
        f.write('0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n9\n$INSUNITS\n70\n6\n0\nENDSEC\n'
                '0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLTYPE\n70\n1\n0\nLTYPE\n2\nCONTINUOUS\n70\n0\n3\nSolid line\n72\n65\n73\n0\n40\n0.0\n0\nENDTAB\n'
                '0\nTABLE\n2\nLAYER\n70\n%d\n%s\n0\nENDTAB\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n%s\n0\nENDSEC\n0\nEOF\n' % (len(capas), tabla, '\n'.join(ent)))


def _dxf_corte(ent, capas, corte, titulo, k, h, dy):
    zs = corte.cotas()
    z0 = (min(zs) - max((max(zs) - min(zs)) * .15, 2 * h / k)) * k
    alto = max(zs) * k

    def poli(capa, pts, cerrada=False):
        ent.append('0\nPOLYLINE\n8\n%s\n66\n1\n10\n0.0\n20\n0.0\n30\n0.0\n70\n%d' % (capa, int(cerrada)))
        for x, y in pts:
            ent.append('0\nVERTEX\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0' % (capa, x, y + dy))
        ent.append('0\nSEQEND\n8\n%s' % capa)

    def texto(capa, x, y, s, alt=h, giro=0, centro=False):
        y += dy
        ent.append('0\nTEXT\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0\n40\n%.4f\n1\n%s\n50\n%g' % (capa, x, y, alt, _texto(s), giro)
                   + ('\n72\n1\n11\n%.4f\n21\n%.4f\n31\n0.0' % (x, y) if centro else ''))

    corridas, r = [], []
    for p in corte.puntos + [(0, None, 0, 0)]:
        if p[1] is None:
            if len(r) > 1:
                corridas.append(r)
            r = []
        else:
            r.append((p[0], p[1] * k))
    for r in corridas:
        poli('CT_TERRENO', r)
    poli('CT_EJES', [(0, z0), (corte.longitud, z0)])
    for t in corte.tramos:
        capa = 'CT_' + _capa(t.capa)
        capas.setdefault(capa, 1 + len(capas) % 6)
        for r in corridas:
            s = [p for p in r if t.ini <= p[0] <= t.fin]
            if len(s) > 1:
                poli(capa, [(s[0][0], z0)] + s + [(s[-1][0], z0)], True)
        y = alto + h * (3 + 4 * t.nivel)
        for d in (t.ini, t.fin):
            poli('CT_LIMITES', [(d, z0), (d, y + h)])
        poli('CT_LIMITES', [(t.ini, y), (t.fin, y)])
        texto('CT_TEXTOS', (t.ini + t.fin) / 2, y + h * .6, '%d. %s (%s m)' % (t.num, t.nombre, n(t.longitud, 1)), centro=True)
        for d, z in ((t.ini, t.z_ini), (t.fin, t.z_fin)):
            if z is not None:
                texto('CT_TEXTOS', d + h * .4, z * k + h * .6, n(z, 1))
    sup = alto + h * (5 + 4 * max((t.nivel for t in corte.tramos), default=0))
    for q in corte.cruces:
        poli('CT_REFERENCIAS', [(q.d, q.z * k if q.z is not None else z0), (q.d, sup)])
        texto('CT_REFERENCIAS', q.d + h * .4, sup + h * .5, q.nombre, giro=90)
    texto('CT_TEXTOS', 0, z0 - 3 * h, titulo or 'Corte territorial', h * 1.5)
    texto('CT_TEXTOS', 0, z0 - 5 * h, 'Unidades: metros. ' + (
        'Escala vertical real: Y = cota%s.' % (' - %g' % -dy if dy else '') if k == 1 else 'EXAGERACIÓN VERTICAL %g: Y = cota x %g%s. No medir alturas ni pendientes.' % (k, k, ' - %g' % -dy if dy else '')))
