"""Carga del tráfico: aforos (datos publicados, cada uno en su tramo de 1 km) y la IMD de cada tramo de 1 km
(columnas imd, nivel, metodo y aforo_id de tramos_definitiva).

Entradas: /trafico/aforos_estado_mitma_*_acoruna.csv (Ministerio, IMD por tramo de PK)
          /trafico/aforos_xunta_*.csv               (Xunta, IMD por estación)
"""
import csv, glob, os, re

import psycopg2.extras

from ..config import DIST_AFORO_EN_TRAMO, IMD_SIN_AFORO, NIVELES, TRAFICO
from ..util import log


def nivel_trafico(imd, metodo):
    if metodo == "sin aforo":
        return "Muy bajo"
    return next(n for umbral, n in NIVELES if imd >= umbral)


def leer_csv_trafico(patron):
    """Lee el CSV más reciente que cumple el patrón. Devuelve (filas, año sacado del nombre del fichero)."""
    ficheros = sorted(glob.glob(patron))
    if not ficheros:
        log(f"  tráfico: no hay ficheros {patron}")
        return [], None
    anio = int(re.search(r"_(\d{4})", os.path.basename(ficheros[-1])).group(1))
    with open(ficheros[-1], encoding="utf-8-sig") as fh:
        filas = list(csv.DictReader(fh, delimiter=";"))
    return filas, anio


def cargar_aforos(cur, red):
    """Rellena aforos (tramo_id = tramo de 1 km de su carretera con el PK más cercano al del aforo).

    Devuelve {codigo de carretera: [(aforo_id, pk_inicio, pk_fin, imd), ...]}."""
    cur.execute("SELECT codigo, carretera_id, pk_inicio, pk_fin, n_tramos FROM carreteras")
    info = {r[0]: r[1:] for r in cur.fetchall()}
    filas = []

    # Ministerio: IMD por tramo de PK (Red del Estado)
    est, anio = leer_csv_trafico(f"{TRAFICO}/aforos_estado_mitma_*_acoruna.csv")
    for r in est:
        imd, pes = int(r["imd_total"]), int(r["imd_pesados"]) if r["imd_pesados"] else None
        filas.append((r["carretera"], "Ministerio de Transportes", anio, float(r["pk_inicio"]), float(r["pk_fin"]), imd, round(100 * pes / imd, 1) if pes is not None and imd else None))

    # Xunta: IMD por estación (Rede Autonómica). Las AG/CG/VG de otras provincias se descartan por PK.
    xun, anio_x = leer_csv_trafico(f"{TRAFICO}/aforos_xunta_*.csv")
    fuera = 0
    for r in xun:
        codigo, pk = r["carretera"], float(r["pk"])
        # Las AC- son todas de la provincia. Las AG/CG/VG pueden ser de otra provincia: se quedan si la carretera
        # está en el mapa y el PK cae en su tramo coruñés (si el IGN da un rango de PK fiable, de 1 km o más).
        _, pki, pkf, n_tramos = info.get(codigo, (None, None, None, 0))
        if not codigo.startswith("AC-"):
            rango_fiable = pki is not None and float(pkf) - float(pki) >= 1
            if not n_tramos or (rango_fiable and not float(pki) - 2 <= pk <= float(pkf) + 2):
                fuera += 1
                continue
        imd, pct = int(r["imd_total"]), float(r["pct_pesados"]) if r["pct_pesados"] else None
        filas.append((codigo, "Xunta de Galicia", anio_x, pk, pk, imd, pct))

    codigos = [f[0] for f in filas]
    filas = [(red.tramo_en(f[0], (f[3] + f[4]) / 2),) + f[1:] for f in filas]
    aforos = psycopg2.extras.execute_values(
        cur, "INSERT INTO aforos (tramo_id, fuente, anio, pk_inicio, pk_fin, imd, pct_pesados) "
             "VALUES %s RETURNING aforo_id, pk_inicio, pk_fin, imd", filas, fetch=True)
    por_carretera = {}
    for codigo, (aforo_id, pki, pkf, imd) in zip(codigos, aforos):
        por_carretera.setdefault(codigo, []).append((aforo_id, float(pki), float(pkf), imd))
    sin_tramo = sum(f[0] is None for f in filas)
    log(f"aforos: {len(est)} tramos del Ministerio + {len(xun) - fuera} estaciones de la Xunta "
        f"({fuera} descartadas por estar fuera de la provincia) en {len(por_carretera)} carreteras | sin tramo: {sin_tramo}")
    return por_carretera


def asignar_trafico(cur, por_carretera):
    """IMD de cada tramo de 1 km a partir de los aforos de su carretera (columnas de tráfico de tramos_definitiva)."""
    cur.execute("SELECT t.tramo_id, c.codigo, t.pk_estimado FROM tramos_definitiva t JOIN carreteras c USING (carretera_id)")
    asignados, cuenta = [], {}
    for tramo_id, codigo, pk in cur.fetchall():
        afs = por_carretera.get(codigo)
        if not afs:
            aforo_id, imd, metodo = None, IMD_SIN_AFORO, "sin aforo"
        elif pk is None:
            aforo_id, imd, metodo = None, round(sum(a[3] for a in afs) / len(afs)), "media de la carretera"
        else:
            pk = float(pk)
            dist = lambda a: 0.0 if a[1] <= pk <= a[2] else min(abs(pk - a[1]), abs(pk - a[2]))
            aforo_id, pki, pkf, imd = min(afs, key=dist)
            tolerancia = 0.1 if pkf > pki else DIST_AFORO_EN_TRAMO  # tramo del Ministerio / estación de la Xunta
            metodo = "aforo en el tramo" if dist((aforo_id, pki, pkf, imd)) <= tolerancia else "aforo más cercano"
        asignados.append((tramo_id, aforo_id, imd, nivel_trafico(imd, metodo), metodo))
        cuenta[metodo] = cuenta.get(metodo, 0) + 1
    psycopg2.extras.execute_values(
        cur, "UPDATE tramos_definitiva t SET aforo_id = v.aforo_id::integer, imd = v.imd::integer, nivel = v.nivel, "
             "metodo = v.metodo FROM (VALUES %s) AS v (tramo_id, aforo_id, imd, nivel, metodo) WHERE t.tramo_id = v.tramo_id",
        asignados, page_size=5000)
    log(f"tráfico: IMD en {len(asignados)} tramos | " + " | ".join(f"{k}: {v}" for k, v in sorted(cuenta.items())))


def cargar_trafico(cur, red):
    asignar_trafico(cur, cargar_aforos(cur, red))
