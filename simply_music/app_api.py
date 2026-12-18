"""API de la app Android (Fase 6): las pantallas llaman a estas funciones y reciben JSON (texto).

Las tareas largas (simular, aplicar) corren en un hilo; la pantalla pregunta status() cada medio segundo.
"Aplicar" usa exactamente el plan de la última simulación: lo que viste es lo que se copia.
Mismas garantías que el CLI: la carpeta de música es de solo lectura y deshacer no borra nada.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import traceback
from collections import Counter
from pathlib import Path

from .analyze import analyze
from .cache import atomic_write_bytes
from .config import ConfigError, load_config, require_contact
from .enrich import Enricher, save_choice
from .executor import ExecutionError, Executor, audit_log_for, check_space, list_runs
from .executor import undo as undo_run
from .models import ActionType
from .organizer import LayoutError, build_library_plan
from .report import build_rows, write_report
from .scanner import AUDIO_EXTENSIONS

DEFAULTS = {"input": "/storage/emulated/0/Music", "output": "/storage/emulated/0/Música Organizada",
            "contact": "", "aliases": {}}
BAD_DIR = "_ilegibles"   # dentro de la biblioteca nueva: los ilegibles que el usuario apartó de su música
EXPECTED = (ConfigError, LayoutError, ExecutionError, FileNotFoundError, PermissionError, ValueError)
_HTTP = None   # las pruebas ponen aquí un cliente simulado
_lock = threading.Lock()
_s: dict = {"files": None, "job": None, "last": None, "jobs": 0}


def _j(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)


def init(files_dir: str) -> str:
    """Una vez al abrir la app: carpeta privada de la app (ajustes y caché)."""
    _s["files"] = Path(files_dir)
    _s["files"].mkdir(parents=True, exist_ok=True)
    return _j({"ok": True})


def reset() -> None:
    _s.update(files=None, job=None, last=None)


# ---------- Ajustes ----------

def _settings() -> dict:
    s = dict(DEFAULTS)
    try:
        s.update(json.loads((_s["files"] / "settings.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    return s


def get_settings() -> str:
    return _j(_settings())


def save_settings(values) -> str:
    values = json.loads(values) if isinstance(values, str) else values
    s = _settings()
    s.update({k: v for k, v in values.items() if k in DEFAULTS})
    atomic_write_bytes(_s["files"] / "settings.json", _j(s).encode("utf-8"))
    return _j(s)


def _cfg() -> dict:
    s = _settings()
    return load_config(None, input_dir=s["input"], output_dir=s["output"], network={"contact": s["contact"]},
                       cache={"dir": _s["files"] / "cache"}, artists={"aliases": s["aliases"]})


def _key(s: dict) -> str:
    return _j([s["input"], s["output"], s["contact"], s["aliases"]])


# ---------- Tareas en segundo plano ----------

def _start(kind: str, work) -> str:
    with _lock:
        job = _s["job"]
        if job and job["state"] == "running":
            return _j({"error": "Ya hay una tarea en curso."})
        _s["jobs"] += 1
        job = {"id": _s["jobs"], "kind": kind, "state": "running", "phase": "", "done": 0, "total": None,
               "result": None, "error": None}
        _s["job"] = job

    def progress(phase, done, total=None):
        job.update(phase=phase, done=done, total=total)

    def run():
        try:
            job["result"] = work(progress)
            job["state"] = "done"
        except EXPECTED as e:
            job.update(state="error", error=str(e))
        except Exception as e:   # un fallo inesperado se muestra, no cierra la app
            job.update(state="error", error=f"{type(e).__name__}: {e}", trace=traceback.format_exc())

    threading.Thread(target=run, daemon=True).start()
    return _j({"ok": True, "id": job["id"]})


def status() -> str:
    return _j(_s["job"] or {"state": "idle"})


# ---------- Simular ----------

def _options(r, min_score: float) -> list:
    """Discos entre los que puede elegir el usuario: el propuesto y los resultados seguros, sin repetir."""
    if r is None or r.candidate is None or r.status not in ("review", "matched"):
        return []
    seen, out = set(), []
    for c in [r.candidate] + [c for s, c in r.alternatives if s >= min_score]:
        k = (c.album, c.year, c.track_no)
        if c.album and k not in seen:
            seen.add(k)
            out.append(c)
    return out


def simulate() -> str:
    settings = _settings()

    def work(progress):
        cfg = _cfg()
        require_contact(cfg)
        _s["last"] = None
        enricher = Enricher.from_config(cfg, http=_HTTP)   # _HTTP: solo en pruebas
        tracks, errors, groups, plan, results = analyze(cfg, enricher=enricher, progress=progress)
        build_library_plan(tracks, groups, plan, cfg)
        out = cfg["output_dir"]
        write_report(out / cfg["logging"]["report_csv"], plan, results, errors)
        by_path = {str(r.track.path): r for r in results}
        min_score = cfg["metadata"]["min_match_score"]
        options, rows = {}, []
        for row in build_rows(plan, results, errors):
            r = by_path.get(row["archivo"])
            opts = _options(r, min_score) if r and (r.status == "review" or "empate" in r.message) else []
            if opts:
                options[row["archivo"]] = opts
            dest = row.get("destino") or ""
            rows.append({"file": row["archivo"], "name": os.path.basename(row["archivo"]),
                         "action": row.get("accion", ""), "metadata": row.get("metadata", ""),
                         "destination": os.path.relpath(dest, out) if dest else "",
                         "confidence": row.get("confianza", ""), "changes": row.get("cambios", ""),
                         "cover": row.get("caratula") == "sí",
                         "note": re.sub(r"^\w+Error: ", "", row.get("nota", "")),   # sin nombres técnicos
                         "options": [{"album": c.album, "year": c.year, "track_no": c.track_no, "source": c.source,
                                      "artwork_url": c.artwork_url, "compilation": c.compilation} for c in opts]})
        kinds = Counter(a.type for a in plan.actions)
        status_count = Counter(r.status for r in results)
        _s["last"] = {"key": _key(settings), "cfg": cfg, "plan": plan, "options": options, "applied": False,
                      "unreadable": {str(path) for path, _ in errors}}
        return {"summary": {"read": len(tracks), "unreadable": len(errors), "duplicate_groups": len(groups),
                            "copy": kinds[ActionType.COPY], "quarantine": kinds[ActionType.QUARANTINE],
                            "tagged": kinds[ActionType.TAG], "covers": kinds[ActionType.COVER],
                            "review": status_count["review"], "output": str(out)},
                "rows": rows}

    return _start("simulate", work)


def choose(file: str, option) -> str:
    """option: número de la lista de discos, "keep" (sin disco) o None/"" (que decida la app)."""
    last = _s["last"]
    if not last:
        return _j({"error": "Primero simula."})
    if option in (None, "", "auto"):
        choice = None
    elif option == "keep":
        choice = "keep"
    else:
        opts = last["options"].get(file) or []
        try:
            choice = opts[int(option)]
        except (ValueError, IndexError):
            return _j({"error": "Ese disco no está en la lista."})
    try:
        save_choice(last["cfg"], Path(file), choice)
    except (OSError, ValueError) as e:
        return _j({"error": str(e)})
    last["changed"] = True   # el plan ya no refleja las elecciones: hay que volver a simular
    return _j({"ok": True})


# ---------- Aplicar, historial y deshacer ----------

def apply() -> str:
    last = _s["last"]
    if not last:
        return _j({"error": "Primero simula: se aplica exactamente lo que ves en la simulación."})
    if last["key"] != _key(_settings()):
        return _j({"error": "Cambiaste los ajustes después de simular. Vuelve a simular."})
    if last.get("changed"):
        return _j({"error": "Elegiste discos después de simular. Vuelve a simular para verlos en el plan."})
    if last["applied"]:
        return _j({"error": "Esa simulación ya se aplicó. Vuelve a simular para ver el estado actual."})
    cfg, plan = last["cfg"], last["plan"]

    def work(progress):
        need, free = check_space(plan, cfg["output_dir"])
        last["applied"] = True
        s = Executor(cfg).run(plan, progress=lambda i, n: progress("copy", i, n))
        created = [e["target"] for e in audit_log_for(cfg).entries()
                   if e.get("run") == s.run_id and e.get("status") == "ok"
                   and e.get("op") in ("copy", "quarantine", "cover_jpg")]
        return {"run_id": s.run_id, "counts": dict(s.counts), "errors": s.errors, "created": created,
                "bytes": need, "free": free}

    return _start("apply", work)


def runs() -> str:
    try:
        items = list_runs(_cfg())
    except EXPECTED as e:
        return _j({"error": str(e)})
    return _j(sorted(items, key=lambda r: str(r.get("ts")), reverse=True))


def undo(run_id: str, apply_it) -> str:
    apply_it = apply_it is True or str(apply_it).lower() == "true"
    try:
        items = undo_run(_cfg(), run_id, apply=apply_it)
    except EXPECTED as e:
        return _j({"error": str(e)})
    return _j({"movable": sum(s == "se movería a la papelera" for _, s in items),
               "moved": sum(s == "movido a la papelera" for _, s in items),
               "items": [{"path": p, "status": s} for p, s in items]})


# ---------- Archivos ilegibles: apartar, devolver, eliminar ----------
# Única excepción a "la música solo se lee": el usuario lo pide con un botón y confirma. Apartar MUEVE el
# archivo (se puede devolver); eliminar solo se permite dentro de la carpeta de apartados.

def _bad_root(cfg: dict) -> Path:
    return cfg["output_dir"] / BAD_DIR


def _free(path: Path) -> Path:
    n, cand = 2, path
    while cand.exists():
        cand = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return cand


def quarantine_bad(file: str) -> str:
    last = _s["last"]
    if not last or file not in last["unreadable"]:
        return _j({"error": "Solo se pueden apartar archivos que la última simulación marcó como ilegibles."})
    cfg, src = last["cfg"], Path(file)
    try:
        rel = src.resolve().relative_to(cfg["input_dir"])
        dst = _free(_bad_root(cfg) / rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
    except (OSError, ValueError) as e:
        return _j({"error": f"No pude apartarlo: {e}"})
    audit_log_for(cfg).write(op="move_bad", status="ok", source=str(src), target=str(dst))
    last["unreadable"].discard(file)
    return _j({"ok": True, "target": str(dst)})


def _inside_bad(cfg: dict, path: str) -> Path | None:
    p = Path(path).resolve()
    root = _bad_root(cfg).resolve()
    return p if root in p.parents and p.is_file() else None


def _origins(cfg: dict) -> dict:
    """Ruta apartada -> ruta original, según el registro (la última anotación manda)."""
    found = {}
    for e in audit_log_for(cfg).entries():
        if e.get("op") == "move_bad" and e.get("status") == "ok":
            found[e["target"]] = e["source"]
        elif e.get("op") in ("restore_bad", "delete_bad"):
            found.pop(e.get("source"), None)
    return found


def list_bad() -> str:
    try:
        cfg = _cfg()
    except EXPECTED as e:
        return _j({"error": str(e)})
    root, origins = _bad_root(cfg), _origins(cfg)
    files = sorted(p for p in root.rglob("*") if p.is_file()) if root.is_dir() else []
    return _j({"files": [{"path": str(p), "name": p.name, "size": p.stat().st_size,
                          "original": origins.get(str(p))} for p in files]})


def restore_bad(path: str) -> str:
    cfg = _cfg()
    p = _inside_bad(cfg, path)
    original = _origins(cfg).get(str(p)) if p else None
    if not original:
        return _j({"error": "No sé de dónde salió ese archivo: no lo puedo devolver."})
    if os.path.exists(original):
        return _j({"error": f"Ya hay un archivo en {original}: no lo sobrescribo."})
    try:
        Path(original).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), original)
    except OSError as e:
        return _j({"error": f"No pude devolverlo: {e}"})
    audit_log_for(cfg).write(op="restore_bad", status="ok", source=str(p), target=original)
    return _j({"ok": True})


def delete_bad(path: str) -> str:
    cfg = _cfg()
    p = _inside_bad(cfg, path)
    if not p:
        return _j({"error": "Solo se pueden eliminar archivos apartados."})
    try:
        p.unlink()
    except OSError as e:
        return _j({"error": f"No pude eliminarlo: {e}"})
    audit_log_for(cfg).write(op="delete_bad", status="ok", source=str(p))
    return _j({"ok": True})


# ---------- Ver la biblioteca organizada ----------

def library() -> str:
    """Discos (Artista/Álbum, con cover.jpg) y canciones sin disco (Artista/), tal como quedaron copiados."""
    out = _cfg()["output_dir"]
    albums, loose = [], []

    def audio(d: Path) -> list[str]:
        return sorted((f.name for f in d.iterdir() if f.is_file() and f.name.lower().endswith(AUDIO_EXTENSIONS)),
                      key=str.lower)

    if out.is_dir():
        for artist in sorted((d for d in out.iterdir() if d.is_dir() and not d.name.startswith("_")),
                             key=lambda d: d.name.lower()):
            if tracks := audio(artist):
                loose.append({"artist": artist.name, "tracks": tracks})
            for album in sorted((d for d in artist.iterdir() if d.is_dir()), key=lambda d: d.name.lower()):
                if tracks := audio(album):
                    cover = album / "cover.jpg"
                    albums.append({"artist": artist.name, "album": album.name,
                                   "cover": str(cover) if cover.is_file() else None, "tracks": tracks})
    songs = sum(len(a["tracks"]) for a in albums) + sum(len(a["tracks"]) for a in loose)
    return _j({"albums": albums, "loose": loose, "songs": songs})


# ---------- Selector de carpetas ----------

def list_dirs(path: str) -> str:
    p = Path(path)
    try:
        entries = list(os.scandir(p))
    except OSError as e:
        return _j({"error": f"No puedo abrir {p}: {e.strerror or e}"})
    dirs = sorted((e.name for e in entries if e.is_dir() and not e.name.startswith(".")), key=str.lower)
    audio = sum(1 for e in entries if e.is_file() and e.name.lower().endswith(AUDIO_EXTENSIONS))
    return _j({"path": str(p), "parent": str(p.parent) if p.parent != p else None,
               "dirs": [{"name": d, "path": str(p / d)} for d in dirs], "audio_files": audio})
