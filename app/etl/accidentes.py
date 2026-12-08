"""Carga de accidentes (incidencias) desde /incidencias/accidentes_dgt_acoruna_*.csv (microdatos de la DGT).

La DGT no publica coordenadas. Cada accidente con carretera y punto kilométrico se sitúa así:
  1. se interpola su PK entre los dos hitos kilométricos del IGN de esa carretera que lo rodean;
  2. el punto se ajusta a la línea de la carretera (el trozo del GPKG más cercano, a menos de 1 km), y se guarda
     el tramo de 1 km al que pertenece (tramo_id). Es la única relación del accidente: su carretera y su municipio
     se sacan del tramo.
Si la carretera no tiene hitos o el PK cae fuera de ellos, el accidente se guarda sin posición.
"""
import csv, glob, math

import psycopg2.extras

from ..config import INCIDENCIAS
from ..util import hav, log

AJUSTE_MAX_M = 1000   # distancia máxima para ajustar el punto a la carretera


def leer_accidentes():
    """Todos los accidentes del CSV más reciente (sin límite de antigüedad)."""
    ficheros = sorted(glob.glob(f"{INCIDENCIAS}/accidentes_dgt_acoruna_*.csv"))
    if not ficheros:
        log("  accidentes: no hay ficheros")
        return []
    with open(ficheros[-1], encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh, delimiter=";"))


def _proyectar(p, a, b):
    """Punto de la recta a-b más cercano a p (coordenadas lon/lat, aproximación plana válida a escala de km)."""
    k = math.cos(math.radians(p[1]))
    ax, ay, bx, by, px, py = a[0] * k, a[1], b[0] * k, b[1], p[0] * k, p[1]
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


class Ubicador:
    """Sitúa un PK de una carretera usando los hitos del IGN y la forma de sus tramos."""

    def __init__(self, pkpts, tramos):
        self.hitos = {}
        for c, hs in pkpts.items():   # un hito por PK (algunas carreteras tienen uno por calzada)
            vistos = {}
            for pk, xy in hs:
                vistos.setdefault(pk, xy)
            self.hitos[c] = sorted(vistos.items())
        self.tramos = {}
        for c, ts in tramos.items():   # con su caja envolvente, para descartar rápido los lejanos
            self.tramos[c] = [(t["id"], t["coords"], min(x for x, _ in t["coords"]), max(x for x, _ in t["coords"]),
                               min(y for _, y in t["coords"]), max(y for _, y in t["coords"])) for t in ts]

    def __call__(self, codigo, km):
        hs = self.hitos.get(codigo)
        if not hs or km is None or not hs[0][0] - 0.5 <= km <= hs[-1][0] + 0.5:
            return None
        antes = [h for h in hs if h[0] <= km] or hs[:1]
        despues = [h for h in hs if h[0] >= km] or hs[-1:]
        (pa, ca), (pb, cb) = antes[-1], despues[0]
        t = (km - pa) / (pb - pa) if pb != pa else 0
        p = (ca[0] + (cb[0] - ca[0]) * t, ca[1] + (cb[1] - ca[1]) * t)
        # ajuste a la carretera
        mejor, d = (None, p), AJUSTE_MAX_M
        caja = 0.012   # ~1 km en grados
        for tid, cs, x0, x1, y0, y1 in self.tramos.get(codigo, []):
            if x1 < p[0] - caja or x0 > p[0] + caja or y1 < p[1] - caja or y0 > p[1] + caja:
                continue
            for i in range(len(cs) - 1):
                q = _proyectar(p, cs[i], cs[i + 1])
                dq = hav(p, q)
                if dq < d:
                    mejor, d = (tid, q), dq
        return mejor[0], mejor[1]


def cargar_accidentes(cur, filas, red):
    """Rellena accidentes. tramo_id es el tramo de 1 km (tramos_definitiva) del tramo del IGN donde cae."""
    ubicar = Ubicador(red.pkpts, red.tramos_ign)
    salida, situados, en_tramo = [], 0, 0
    for r in filas:
        codigo = r["carretera"]
        km = float(r["km"]) if r["km"] != "" else None
        pos = ubicar(codigo, km) if codigo else None
        fid, (lon, lat) = pos if pos else (None, (None, None))
        tramo_id = red.principal.get(fid) if fid is not None else None
        situados += pos is not None
        en_tramo += tramo_id is not None
        n = lambda c: int(r[c]) if r[c] != "" else 0
        salida.append((
            int(r["id_dgt"]), int(r["anio"]), int(r["mes"]), r["dia_semana"] or None, int(r["hora"]) if r["hora"] != "" else None,
            tramo_id, codigo or r["carretera_dgt"] or None, km, round(lat, 6) if lat is not None else None, round(lon, 6) if lon is not None else None,
            r["tipo_accidente"] or None, n("fallecidos_30d"), n("heridos_graves_30d"), n("heridos_leves_30d"),
            int(r["vehiculos"]) if r["vehiculos"] != "" else None))
    psycopg2.extras.execute_values(
        cur, "INSERT INTO accidentes (id_dgt, anio, mes, dia_semana, hora, tramo_id, via_dgt, km, "
             "lat, lon, tipo_accidente, fallecidos, heridos_graves, heridos_leves, vehiculos) VALUES %s", salida, page_size=2000)
    log(f"accidentes: {len(salida)} | situados en el mapa: {situados} (ajustados a un tramo: {en_tramo}) | "
        f"sin posición: {len(salida) - situados}")
