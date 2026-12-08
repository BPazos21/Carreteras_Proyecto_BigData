"""Carga de inversiones y su reparto entre los tramos de 1 km (inversion_tramo).

Entradas: /datos/procesado/obras_contratos_carreteras_interurbanas_acoruna_*.csv (oficiales),
          /datos/procesado/inversiones_prensa_portais_acoruna_*.csv (ampliados)
          y placsp_carreteras_acoruna.csv si existe.
"""
import csv, glob, os, re
from decimal import Decimal

import psycopg2.extras

from .limpieza import limpiar
from ..config import INVERSION
from ..util import codigos_de, concellos_en, hav, log, num

PK_RANGE_RE = re.compile(r"P\.?[QK]\.?\s*(\d+)\+(\d+)\s*(?:-|ao|al|a|hasta)\s*(?:P\.?[QK]\.?\s*)?(\d+)\+(\d+)", re.I)
PK_ONE_RE = re.compile(r"P\.?[QK]\.?\s*(\d+)\+(\d+)", re.I)


def pk_range(text):
    """Tramo kilométrico citado en el texto: 'PQ 0+000 ao 2+543' -> (0.0, 2.543); un solo PK -> ±0,5 km."""
    m = PK_RANGE_RE.search(text or "")
    if m:
        a = int(m.group(1)) + int(m.group(2)) / 1000
        b = int(m.group(3)) + int(m.group(4)) / 1000
        return (min(a, b), max(a, b))
    m = PK_ONE_RE.search(text or "")
    if m:
        p = int(m.group(1)) + int(m.group(2)) / 1000
        return (max(0, p - 0.5), p + 0.5)
    return None


def leer_inversiones():
    """Lee y limpia las inversiones de los CSV. Cada una lleva sus códigos de carretera, concellos y PK."""
    acts = []
    for f in sorted(glob.glob(f"{INVERSION}/obras_contratos_carreteras_interurbanas_acoruna_*.csv")):
        with open(f, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                estatal = r["ambito"].startswith("Estatal")
                acts.append({
                    "origen": "oficial", "fuente": r["fuente"], "tipo_fuente": "Boletín oficial / contratación pública",
                    "fecha": r["fecha_publicacion"], "ejercicio": int(r["fecha_publicacion"][:4]) if r["fecha_publicacion"] else None,
                    "carretera_txt": r["carretera"], "municipios_txt": r["municipios"], "objeto": r["objeto"],
                    "importe_eur": num(r["importe_adjudicacion_eur"]),
                    "geo": "ninguna" if estatal else "carretera", "url": r["url"],
                })
    for f in sorted(glob.glob(f"{INVERSION}/inversiones_prensa_portais_acoruna_*.csv")):
        with open(f, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                acts.append({
                    "origen": "ampliado", "fuente": r["fuente"], "tipo_fuente": r["tipo_fuente"],
                    "fecha": r["fecha_publicacion"] or r["ejercicio"], "ejercicio": int(r["ejercicio"]) if r["ejercicio"] else None,
                    "carretera_txt": r["carretera"], "municipios_txt": r["municipios"], "objeto": r["objeto"],
                    "importe_eur": num(r["importe_eur"]), "geo": r["geo"], "url": r["url"],
                })
    placsp = f"{INVERSION}/placsp_carreteras_acoruna.csv"
    if os.path.exists(placsp):  # se incorpora automáticamente si se genera
        with open(placsp, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                if r.get("posible_urbano") == "SI" or r["estado"] == "Anulada":
                    continue
                acts.append({
                    "origen": "oficial", "fuente": "PLACSP", "tipo_fuente": "Plataforma de Contratación",
                    "fecha": r["actualizado"][:10], "ejercicio": int(r["actualizado"][:4]) if r["actualizado"] else None,
                    "carretera_txt": "", "municipios_txt": r["lugar"], "objeto": r["titulo"],
                    "importe_eur": num(r["importe_sin_iva"]), "geo": "carretera", "url": r["url"],
                })
    for a in acts:
        a["pk"] = pk_range(a["objeto"]) if not a["fuente"].startswith("TED") else None
        a["codigos"] = codigos_de(a["carretera_txt"], a["objeto"])
        a["municipios"] = concellos_en(a["municipios_txt"])
        limpiar(a)
    # los contratos oficiales que citan un tramo kilométrico (PK) no se cargan (decisión del proyecto, dic. 2026)
    con_pk = [a for a in acts if a["origen"] == "oficial" and a["pk"]]
    if con_pk:
        log(f"  inversiones: {len(con_pk)} contratos oficiales con PK descartados")
        acts = [a for a in acts if not (a["origen"] == "oficial" and a["pk"])]
    return acts


def tramos_de(a, tramos, pkpts):
    """Tramos del IGN (fid) que cubre una inversión: los de sus carreteras, recortados por PK si se conoce.

    Devuelve (fids, recortado): recortado = True si se ha podido recortar por PK."""
    out, recortado = [], False
    for c in [c for c in a["codigos"] if c in tramos]:
        cand = tramos[c]
        if a["pk"] and pkpts.get(c):
            lo, hi = a["pk"]
            pts = pkpts[c]
            keep = []
            for s in cand:
                mid = s["coords"][len(s["coords"]) // 2]
                # PK estimado del punto medio: interpolación entre los dos hitos kilométricos más cercanos
                (pa, ca), (pb, cb) = sorted(pts, key=lambda p: hav(p[1], mid))[:2] if len(pts) > 1 else (pts[0], pts[0])
                da, db = hav(ca, mid), hav(cb, mid)
                pk_est = pa + (pb - pa) * da / (da + db) if da + db > 0 else pa
                if lo - 0.15 <= pk_est <= hi + 0.15:
                    keep.append(s)
            recortado = recortado or bool(keep)
            cand = keep or cand
        out.extend(s["id"] for s in cand)
    return out, recortado


def repartir(importe, n):
    """Importe a partes iguales en n tramos, con 4 decimales; el último se queda el resto para que sume exacto."""
    if importe is None or not n:
        return [None] * n
    total = Decimal(str(importe))
    parte = (total / n).quantize(Decimal("0.0001"))
    return [parte] * (n - 1) + [total - parte * (n - 1)]


def cargar_inversiones(cur, acts, red, mun_ids):
    """Rellena inversiones e inversion_tramo (la única relación de una inversión).

    Cada inversión se reparte a partes iguales entre sus tramos de 1 km:
      - si cita una carretera del IGN: los km de esa carretera (recortados por PK si lo cita)  -> reparto 'pk' / 'carretera'
      - si no, los km de todas las carreteras de sus municipios                                -> reparto 'municipio'
      - contratos estatales supraprovinciales o sin carretera ni municipio reconocible         -> reparto 'ninguno'
    """
    cols = ("tipo_fuente", "fuente", "fecha", "ejercicio", "importe_eur", "url")
    rel_tramo, cuenta = [], {}
    for a in acts:
        tramos, reparto = [], "ninguno"
        if a["geo"] == "carretera":
            fids, recortado = tramos_de(a, red.tramos_ign, red.pkpts)
            tramos = sorted({t for fid in fids for t in red.todos.get(fid, [])})
            reparto = ("pk" if recortado else "carretera") if tramos else "ninguno"
        if not tramos and a["geo"] != "ninguna":
            tramos = sorted({t for m in a["municipios"] for t in red.por_municipio.get(mun_ids[m], [])})
            reparto = "municipio" if tramos else "ninguno"
        cuenta[reparto] = cuenta.get(reparto, 0) + 1
        cur.execute(f"INSERT INTO inversiones ({', '.join(cols)}, reparto) "
                    f"VALUES ({', '.join(['%s'] * len(cols))}, %s) RETURNING inversion_id",
                    [(a[c] or None) if isinstance(a[c], str) else a[c] for c in cols] + [reparto])
        a["id"] = cur.fetchone()[0]
        rel_tramo.extend((a["id"], t, p) for t, p in zip(tramos, repartir(a["importe_eur"], len(tramos))))

    psycopg2.extras.execute_values(cur, "INSERT INTO inversion_tramo (inversion_id, tramo_id, importe_eur) VALUES %s",
                                   rel_tramo, page_size=5000)
    log(f"inversiones: {len(acts)} ({sum(a['origen'] == 'oficial' for a in acts)} oficiales) | reparto: "
        + ", ".join(f"{k} {v}" for k, v in sorted(cuenta.items()))
        + f" | inversion_tramo: {len(rel_tramo)} filas")
