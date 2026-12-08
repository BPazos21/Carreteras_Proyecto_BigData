"""Carga de obras_activas desde /incidencias/dgt_obras_carreteras_acoruna_*.csv (DGT, DATEX II)."""
import csv, glob

import psycopg2.extras

from ..config import INCIDENCIAS
from ..util import log, num


def leer_obras():
    """Todas las obras del CSV más reciente (sin límite de antigüedad)."""
    obras = []
    for f in sorted(glob.glob(f"{INCIDENCIAS}/dgt_obras_carreteras_acoruna_*.csv"))[-1:]:  # el más reciente
        with open(f, encoding="utf-8-sig") as fh:
            obras.extend(csv.DictReader(fh, delimiter=";"))
    return obras


def cargar_obras(cur, obras, red):
    """Rellena obras_activas y obra_tramo (tramos de su carretera entre pk_desde y pk_hasta: su única relación)."""
    rel, sin_tramo, vistos = [], 0, set()
    for r in obras:
        # un registro DATEX II repetido en el CSV se carga una sola vez (registro_id no se guarda en la BD)
        if r["registro_id"]:
            if r["registro_id"] in vistos:
                continue
            vistos.add(r["registro_id"])
        cur.execute(
            "INSERT INTO obras_activas (pk_desde, pk_hasta, lat_desde, lon_desde, lat_hasta, lon_hasta, inicio, fin) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING obra_id",
            (num(r["pk_desde"]), num(r["pk_hasta"]),
             num(r["lat_desde"]), num(r["lon_desde"]), num(r["lat_hasta"]), num(r["lon_hasta"]),
             r["inicio"] or None, r["fin"] or None))
        fila = cur.fetchone()
        tramos = red.tramos_entre(r["carretera"], num(r["pk_desde"]), num(r["pk_hasta"])) if r["carretera"] else []
        sin_tramo += not tramos
        rel.extend((fila[0], t) for t in tramos)
    if rel:
        psycopg2.extras.execute_values(cur, "INSERT INTO obra_tramo (obra_id, tramo_id) VALUES %s", rel)
    log(f"obras_activas: {len(obras)} | obra_tramo: {len(rel)} | sin tramo: {sin_tramo}")
