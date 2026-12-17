"""Reporte CSV de todo lo que se haría (o se hizo): uno por pista. Se abre bien en Excel (UTF-8 con BOM)."""
from __future__ import annotations

import csv
import io
from pathlib import Path

from .cache import atomic_write_bytes
from .models import ActionType, Plan

COLUMNS = ["archivo", "accion", "destino", "motivo", "metadata", "confianza", "cambios", "caratula", "nota"]
ACTION_ES = {"copy": "copiar", "quarantine": "cuarentena", "skip": "omitir"}


def build_rows(plan: Plan, results: list, errors: list) -> list[dict]:
    by = {}
    for a in plan.actions:
        by.setdefault(a.source, {})[a.type] = a
    meta = {r.track.path: r for r in results}
    rows = []
    for source, acts in by.items():
        main = acts.get(ActionType.COPY) or acts.get(ActionType.QUARANTINE) or acts.get(ActionType.SKIP)
        tag, cover, r = acts.get(ActionType.TAG), acts.get(ActionType.COVER), meta.get(source)
        rows.append({
            "archivo": str(source),
            "accion": ACTION_ES.get(main.type.value, main.type.value) if main else "",
            "destino": str(main.target) if main and main.target else "",
            "motivo": main.reason if main else "",
            "metadata": r.status if r else "",
            "confianza": f"{r.score:.2f}" if r and r.score else "",
            "cambios": "; ".join(f"{k}: {v[1]}" for k, v in (tag.changes if tag else {}).items()),
            "caratula": "sí" if cover else "",
            "nota": r.message if r else "",
        })
    rows += [{"archivo": str(p), "accion": "ilegible", "nota": msg} for p, msg in errors]
    return rows


def write_report(path: Path, plan: Plan, results: list, errors: list) -> Path:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, extrasaction="ignore")
    w.writeheader()
    w.writerows(build_rows(plan, results, errors))
    atomic_write_bytes(path, buf.getvalue().encode("utf-8-sig"))
    return path
