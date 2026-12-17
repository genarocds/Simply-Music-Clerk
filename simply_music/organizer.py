"""Fase 4 (planificación): decide a dónde va la copia de cada pista dentro de output_dir.

Solo LEE: calcula rutas y añade acciones COPY / QUARANTINE / SKIP al Plan.
Nada se copia aquí; eso lo hace executor.py y solo con --apply."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from .dedupe import DuplicateGroup
from .models import Action, ActionType, Plan, Track
from .normalize import clean, key, primary_artist, safe_path_part
from .scanner import AUDIO_EXTENSIONS, audio_hash

_TRACK_PREFIX = re.compile(r"\{track[^}]*\}\s*-\s*")   # "{track:02d} - " sobra si no hay número de pista


class LayoutError(ValueError):
    pass


def _changes_by_source(plan: Plan, kind: ActionType) -> dict[Path, dict]:
    return {a.source: a.changes for a in plan.actions if a.type == kind}


def final_values(t: Track, changes: dict, cfg: dict) -> dict:
    """Etiquetas que tendrá la copia: las del archivo más los cambios propuestos (Fase 3)."""
    def get(f):
        return changes[f][1] if f in changes else getattr(t, f)

    unknown = cfg["layout"]["unknown_artist"]
    a = cfg["artists"]
    if t.norm_artist and t.norm_artist != unknown:
        artist = t.norm_artist                       # ya unificado en toda la biblioteca (Fase 2)
    elif get("artist"):                              # el artista llegó de iTunes/MusicBrainz
        aliases = {key(k): v for k, v in a["aliases"].items()}
        raw = str(get("artist"))
        artist = primary_artist(raw, a["separators"], aliases) if a["collaborations"] == "primary" else clean(raw)
    else:
        artist = unknown
    track = get("track_no")
    try:
        track = int(str(track).split("/")[0]) if track not in (None, "") else None
    except ValueError:
        track = None
    return {"artist": artist, "album": clean(get("album")) or None,
            "title": clean(get("title")) or t.norm_title or t.path.stem, "track": track}


def render(template: str, values: dict, ext: str = ".mp3") -> Path:
    """Arma la ruta relativa. Cada valor pasa por safe_path_part: un título con '/' o '..' no crea carpetas.
    La extensión de la plantilla se ignora: la copia conserva la del original (ext)."""
    if values["track"] is None:
        template = _TRACK_PREFIX.sub("", template)
    safe = {k: safe_path_part(v) if isinstance(v, str) else v for k, v in values.items()}
    try:
        parts = [p.format(**safe) for p in template.split("/") if p]
    except (KeyError, ValueError, IndexError) as e:
        raise LayoutError(f"plantilla de carpetas inválida '{template}': {e}") from e
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise LayoutError(f"la plantilla '{template}' produce una ruta inválida")
    last = parts[-1]
    if last.lower().endswith(AUDIO_EXTENSIONS):
        last = last[: last.rfind(".")]
    if not last:
        raise LayoutError(f"la plantilla '{template}' produce un nombre de archivo vacío")
    parts[-1] = last + ext.lower()
    return Path(*parts)


def _fold(p: Path) -> str:
    # Android (almacenamiento compartido) y las tarjetas SD no distinguen mayúsculas: "Bad Bunny" == "bad bunny".
    return unicodedata.normalize("NFC", str(p)).casefold()


class _Namer:
    """Reparte nombres sin choques: dentro del plan y con lo que ya hay en output_dir."""

    def __init__(self, output_dir: Path):
        self.out = output_dir
        self.taken: set[str] = set()

    def place(self, rel: Path, t: Track) -> tuple[Path, bool]:
        """(ruta final, ya_existe_idéntica). Nunca devuelve una ruta ocupada por otro archivo."""
        stem, suffix, n = rel.with_suffix(""), rel.suffix, 1
        while True:
            cand = rel if n == 1 else Path(f"{stem} ({n}){suffix}")
            target = self.out / cand
            if _fold(cand) not in self.taken:
                if not target.exists():
                    self.taken.add(_fold(cand))
                    return target, False
                if target.is_file() and not target.is_symlink() and t.audio_hash \
                        and _same_audio(target, t.audio_hash):
                    self.taken.add(_fold(cand))
                    return target, True       # copia de una corrida anterior: no se repite
            n += 1


def _same_audio(path: Path, expected: str) -> bool:
    try:
        return audio_hash(path) == expected
    except OSError:
        return False


def _inside(child: Path, parent: Path) -> bool:
    c, p = child.resolve(), parent.resolve()
    return c == p or p in c.parents


def build_library_plan(tracks: list[Track], groups: list[DuplicateGroup], plan: Plan, cfg: dict) -> Plan:
    out: Path = cfg["output_dir"]
    src_root: Path = cfg["input_dir"]
    layout, d = cfg["layout"], cfg["duplicates"]
    tags = _changes_by_source(plan, ActionType.TAG)
    dup_of = {id(x): g for g in groups for x in g.duplicates}
    namer = _Namer(out)

    for t in tracks:
        meta = {"audio_hash": t.audio_hash, "size": t.size_bytes}
        g = dup_of.get(id(t))
        if g is not None:
            reason = f"duplicado {g.reason} de {g.keeper.path.name}"
            if d["action"] == "report_only":
                plan.add(Action(ActionType.SKIP, t.path, reason=reason + " (solo reporte)", changes=meta))
                continue
            rel = Path(safe_path_part(d["quarantine_dir"])) / Path(
                *[safe_path_part(p) for p in t.path.relative_to(src_root).parts])
            target, done = namer.place(rel, t)
            kind = ActionType.SKIP if done else ActionType.QUARANTINE
            plan.add(Action(kind, t.path, target, reason + (" (ya en cuarentena)" if done else ""), meta))
            continue

        values = final_values(t, tags.get(t.path, {}), cfg)
        rel = render(layout["with_album"] if values["album"] else layout["without_album"], values, t.path.suffix)
        target, done = namer.place(rel, t)
        if not _inside(target, out):
            raise LayoutError(f"la plantilla saca archivos fuera de output_dir: {target}")
        if done:
            plan.add(Action(ActionType.SKIP, t.path, target, "ya copiada en una corrida anterior", meta))
        else:
            plan.add(Action(ActionType.COPY, t.path, target, "biblioteca", meta))
    return plan
