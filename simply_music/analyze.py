"""Vista previa de SOLO LECTURA (Fases 2–3): escanea, detecta duplicados y propone metadata/carátulas.
No escribe en ningún MP3 ni mueve archivos. No es el CLI final (Fase 4).

Uso: python -m simply_music.analyze --config config.yaml [--offline]
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter

from .config import load_config
from .dedupe import find_duplicates
from .enrich import Enricher
from .models import Plan
from .normalize import normalize_tracks
from .scanner import scan


def _say(msg: str) -> None:
    print("\r" + msg, end="", file=sys.stderr, flush=True)


def _print_progress(phase: str, i: int, n: int | None) -> None:
    _say(f"Escaneando... {i}" if phase == "scan" else f"Buscando metadata {i}/{n}")


def analyze(cfg: dict, enricher: Enricher | None = None, progress=False):
    """progress: True imprime en la terminal; una función f(fase, i, total) lo recibe (la app)."""
    report = progress if callable(progress) else _print_progress if progress else None
    tracks, errors = scan(cfg["input_dir"], progress=(lambda n: report("scan", n, None)) if report else None,
                          exclude=cfg["exclude"])
    normalize_tracks(tracks, cfg)
    groups = find_duplicates(tracks, cfg)
    plan, results = Plan(), []
    if cfg["metadata"]["enabled"]:
        dups = {t.path for g in groups for t in g.duplicates}   # no gasta consultas en duplicados
        results = (enricher or Enricher.from_config(cfg)).enrich(
            tracks, plan, skip=dups,
            progress=(lambda i, n: report("metadata", i, n)) if report else None)
    if progress is True:
        print(file=sys.stderr)
    return tracks, errors, groups, plan, results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Vista previa (solo lectura) de Simply Music Clerk")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--offline", action="store_true", help="usar solo la caché, sin internet")
    args = ap.parse_args(argv)
    cfg = load_config(args.config, network={"offline": True} if args.offline else None)
    try:
        tracks, errors, groups, plan, results = analyze(cfg, progress=True)
    except (FileNotFoundError, PermissionError) as e:
        print(f"No puedo leer la música: {e}")
        print("En Termux: corre `termux-setup-storage`, acepta el permiso y revisa input_dir en config.yaml.")
        return 1
    except KeyboardInterrupt:
        print("\nInterrumpido. Lo ya consultado quedó en la caché; la próxima vez sigue desde ahí.")
        return 130

    print(f"Pistas: {len(tracks)} | ilegibles: {len(errors)} | grupos de duplicados: {len(groups)}")
    print("Metadata:", dict(Counter(r.status for r in results)))
    print("Acciones propuestas:", plan.summary() or "ninguna")
    review = [r for r in results if r.status == "review"]
    if review:
        print("\nPara revisar a mano (no se aplicarán solas):")
        for r in review:
            c = r.candidate
            print(f"  [{r.score:.2f}] {r.track.path.name} -> {c.artist} - {c.title} ({c.album}, {c.year}) · {r.message}")
            for s, alt in r.alternatives[:2]:
                print(f"         o [{s:.2f}] {alt.artist} - {alt.title} ({alt.album}, {alt.year})")
    for p, e in errors:
        print(f"  ilegible: {p} ({e})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
