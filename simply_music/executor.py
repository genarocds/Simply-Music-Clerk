"""Fase 4 (ejecución): crea las copias en output_dir, aplica etiquetas y carátulas y lo anota todo.

Reglas:
- input_dir es de solo lectura: se copia desde ahí, nunca se escribe ahí (tagger.guard lo impide).
- Nunca se sobrescribe un archivo existente en output_dir.
- Cada copia se arma en un temporal, se etiqueta, se verifica que el audio sea idéntico al original
  y solo entonces se coloca en su sitio. Si algo falla, el temporal se borra y no queda nada a medias.
- Cada archivo creado queda en el registro de auditoría (JSONL) con su SHA-256, para poder deshacer.
- Deshacer NO borra: mueve lo creado a una papelera dentro de output_dir."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .models import ActionType, Plan
from .scanner import audio_hash
from .tagger import ProtectedPathError, apply_tags, embed_cover, guard, write_cover_jpg

TRASH_DIR = "_simply_music_papelera"
SPACE_MARGIN = 1.05   # 5 % extra para etiquetas y carátulas


class ExecutionError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def new_run_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


class AuditLog:
    """Una línea JSON por operación, forzada a disco: si Android cierra Termux, lo hecho queda anotado."""

    def __init__(self, path: Path):
        self.path = path

    def write(self, **entry) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S"))
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue            # línea cortada por una interrupción: se ignora
            if isinstance(e, dict):
                out.append(e)
        return out


def audit_log_for(cfg: dict) -> AuditLog:
    return AuditLog(cfg["output_dir"] / cfg["logging"]["audit_log"])


def space_needed(plan: Plan) -> int:
    size = sum(a.changes.get("size", 0) for a in plan.actions
               if a.type in (ActionType.COPY, ActionType.QUARANTINE))
    return int(size * SPACE_MARGIN)


def check_space(plan: Plan, output_dir: Path) -> tuple[int, int]:
    """(necesario, libre). Lanza ExecutionError si no cabe."""
    probe = output_dir
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    need = space_needed(plan)
    if need > free:
        raise ExecutionError(f"no hay espacio: se necesitan {need / 1e6:.0f} MB y hay {free / 1e6:.0f} MB libres")
    return need, free


@dataclass
class RunSummary:
    run_id: str
    counts: Counter = field(default_factory=Counter)
    errors: list[tuple[str, str]] = field(default_factory=list)


class Executor:
    def __init__(self, cfg: dict, run_id: str | None = None):
        self.cfg = cfg
        self.out: Path = cfg["output_dir"]
        self.protected = [cfg["input_dir"]]
        self.log = audit_log_for(cfg)
        self.run_id = run_id or self._unique_run_id()

    def _unique_run_id(self) -> str:
        """Dos corridas en el mismo segundo compartirían identificador y 'undo' desharía las dos."""
        used = {e.get("run") for e in self.log.entries()}
        base = rid = new_run_id()
        n = 2
        while rid in used:
            rid = f"{base}-{n}"
            n += 1
        return rid

    def _place(self, tmp: Path, target: Path) -> None:
        if target.exists():   # alguien lo creó entre el plan y ahora: no se pisa
            raise ExecutionError(f"ya existe {target}")
        os.replace(tmp, target)

    def _copy_one(self, source: Path, target: Path, expected_hash: str | None,
                  tags: dict | None, cover: dict | None) -> Path:
        guard(target, self.protected)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix="." + target.name + ".", suffix=".tmp")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            shutil.copy2(source, tmp)
            with open(tmp, "r+b") as f:
                os.fsync(f.fileno())
            if tmp.stat().st_size != source.stat().st_size:
                raise ExecutionError("la copia no tiene el mismo tamaño que el original")
            if tags:
                apply_tags(tmp, tags, self.protected)
            if cover and cover.get("embed"):
                embed_cover(tmp, Path(cover["image"]).read_bytes(), self.protected,
                            replace=bool(cover.get("replace_existing")))
            if expected_hash and audio_hash(tmp) != expected_hash:
                raise ExecutionError("el audio de la copia no coincide con el original")
            self._place(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return target

    def run(self, plan: Plan, progress=None) -> RunSummary:
        summary = RunSummary(self.run_id)
        tags = {a.source: a.changes for a in plan.actions if a.type == ActionType.TAG}
        covers = {a.source: a.changes for a in plan.actions if a.type == ActionType.COVER}
        work = [a for a in plan.actions if a.type in (ActionType.COPY, ActionType.QUARANTINE)]
        self.log.write(run=self.run_id, op="run_start", input=str(self.cfg["input_dir"]),
                       output=str(self.out), planned=len(work))
        for i, a in enumerate(work, 1):
            if progress:
                progress(i, len(work))
            is_copy = a.type == ActionType.COPY
            t_changes = tags.get(a.source) if is_copy else None
            cover = covers.get(a.source) if is_copy else None
            try:
                target = self._copy_one(a.source, a.target, a.changes.get("audio_hash"), t_changes, cover)
                self.log.write(run=self.run_id, op=a.type.value, status="ok", source=str(a.source),
                               target=str(target), sha256=sha256_file(target), tags=t_changes or {},
                               cover=bool(cover and cover.get("embed")))
                summary.counts[a.type.value] += 1
                if cover and cover.get("save_cover_jpg") and target.parent != self.out:
                    jpg = target.parent / "cover.jpg"
                    if write_cover_jpg(target.parent, Path(cover["image"]).read_bytes(), self.protected):
                        self.log.write(run=self.run_id, op="cover_jpg", status="ok", source=str(a.source),
                                       target=str(jpg), sha256=sha256_file(jpg))
                        summary.counts["cover_jpg"] += 1
            except (OSError, ExecutionError, ProtectedPathError, ValueError) as e:
                msg = f"{type(e).__name__}: {e}"
                summary.errors.append((str(a.source), msg))
                summary.counts["error"] += 1
                self.log.write(run=self.run_id, op=a.type.value, status="error",
                               source=str(a.source), target=str(a.target), error=msg)
        self.log.write(run=self.run_id, op="run_end", counts=dict(summary.counts))
        return summary


# ---------- Deshacer ----------

def list_runs(cfg: dict) -> list[dict]:
    runs: dict[str, dict] = {}
    for e in audit_log_for(cfg).entries():
        rid = e.get("run")
        if not rid:
            continue
        r = runs.setdefault(rid, {"run": rid, "ts": e.get("ts"), "files": 0, "undone": False})
        if e.get("op") in ("copy", "quarantine", "cover_jpg") and e.get("status") == "ok":
            r["files"] += 1
        if e.get("op") == "undo_end":
            r["undone"] = True
    return list(runs.values())


def undo(cfg: dict, run_id: str, apply: bool = False) -> list[tuple[str, str]]:
    """Mueve a la papelera lo que creó esa corrida. Solo archivos dentro de output_dir y sin cambios
    desde entonces (mismo SHA-256): si los editaste después, se dejan donde están."""
    out: Path = cfg["output_dir"]
    log = audit_log_for(cfg)
    created = [e for e in log.entries() if e.get("run") == run_id and e.get("status") == "ok"
               and e.get("op") in ("copy", "quarantine", "cover_jpg")]
    if not created:
        raise ExecutionError(f"no hay archivos registrados para la corrida {run_id} en {log.path}. "
                             "Si la corrida usó otra salida, añade --output CARPETA (la misma que usaste).")
    trash = out / TRASH_DIR / run_id
    protected = [cfg["input_dir"]]
    results = []
    for e in reversed(created):
        p = Path(e["target"])
        try:
            guard(p, protected)
        except ProtectedPathError:
            results.append((str(p), "protegido: no se toca"))
            continue
        if not (p.resolve() != out.resolve() and out.resolve() in p.resolve().parents):
            results.append((str(p), "fuera de output_dir: no se toca"))
        elif not p.is_file() or p.is_symlink():
            results.append((str(p), "ya no existe"))
        elif sha256_file(p) != e.get("sha256"):
            results.append((str(p), "modificado después: se deja"))
        elif not apply:
            results.append((str(p), "se movería a la papelera"))
        else:
            dest = trash / p.resolve().relative_to(out.resolve())
            guard(dest, protected)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, dest)
            _prune_empty(p.parent, out)
            results.append((str(p), "movido a la papelera"))
    if apply:
        log.write(run=run_id, op="undo_end", moved=sum(r[1] == "movido a la papelera" for r in results),
                  trash=str(trash))
    return results


def _prune_empty(folder: Path, stop: Path) -> None:
    """Quita carpetas vacías que dejó el deshacer (solo vacías, solo dentro de output_dir)."""
    stop = stop.resolve()
    folder = folder.resolve()
    while folder != stop and stop in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent
