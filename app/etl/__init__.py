"""CARGA: lee los CSV y el GPKG (solo lectura) y rellena las tablas de PostgreSQL.

Orden (cada paso necesita los ids del anterior):
  red.py          municipios, carreteras, tramos_definitiva (tramos de 1 km) + tramos_definitiva_ign, carretera_municipio
  inversiones.py  inversiones + inversion_tramo (importe repartido entre los tramos)   (limpieza en limpieza.py)
  obras.py        obras_activas + obra_tramo   (incidencias)
  accidentes.py   accidentes (tramo_id)        (incidencias)
  trafico.py      aforos (tramo_id) + IMD de cada tramo (columnas de tramos_definitiva)

Inversiones, obras, accidentes y aforos solo se relacionan con tramos_definitiva; los municipios solo con carreteras.

No hay límite de antigüedad: se cargan todos los registros de cada fichero, sean del año que sean.

Se puede lanzar sola, sin regenerar el mapa:  docker compose exec app python3 -m app.etl
"""
from .accidentes import cargar_accidentes, leer_accidentes
from .inversiones import cargar_inversiones, leer_inversiones
from .obras import cargar_obras, leer_obras
from .red import cargar_mapa, cargar_municipios
from .trafico import cargar_trafico
from ..config import TABLAS
from ..util import log


def cargar(conn, forzar=False):
    """Carga todo en una transacción. Si la BD ya tiene datos y no se fuerza, no hace nada."""
    with conn.cursor() as cur:
        cur.execute("SELECT (SELECT count(*) FROM tramos_definitiva) + (SELECT count(*) FROM inversiones)")
        if cur.fetchone()[0] and not forzar:
            log("la base de datos ya tiene datos: no se recarga (RECARGAR=1 o POST /api/recargar para forzarlo)")
            return
        log("cargando CSV y GPKG en PostgreSQL...")
        cur.execute(f"TRUNCATE {', '.join(TABLAS)} RESTART IDENTITY CASCADE")
        acts, obras, accs = leer_inversiones(), leer_obras(), leer_accidentes()
        # carreteras cuya forma hace falta: las de inversiones a localizar y las de accidentes a situar
        wanted_inv = {c for a in acts if a["geo"] == "carretera" for c in a["codigos"]}
        wanted = wanted_inv | {r["carretera"] for r in accs if r["carretera"]}
        mun_ids = cargar_municipios(cur)
        red = cargar_mapa(cur, wanted, set(mun_ids.values()))
        log(f"carreteras de inversiones a localizar: {len(wanted_inv)} | en el IGN: {len(wanted_inv & red.tramos_ign.keys())}")
        cargar_inversiones(cur, acts, red, mun_ids)
        cargar_obras(cur, obras, red)
        cargar_accidentes(cur, accs, red)
        cargar_trafico(cur, red)
    conn.commit()
    log("carga terminada")
