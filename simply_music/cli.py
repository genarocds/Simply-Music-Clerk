"""Comando final de Simply Music Clerk.

  simply-music [--config config.yaml] [--input DIR] [--output DIR] [--offline] [--no-metadata]
               [--dry-run | --apply] [--yes] [--report archivo.csv]
  simply-music runs  [--config ...]                 lista las corridas aplicadas
  simply-music undo RUN_ID [--config ...] [--apply] mueve a la papelera lo que creó una corrida

Sin --apply solo simula: escanea, propone y escribe el reporte. Nunca modifica input_dir.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from .analyze import analyze
from .config import ConfigError, load_config
from .executor import ExecutionError, Executor, check_space, list_runs, undo
from .models import ActionType, Plan
from .organizer import LayoutError, build_library_plan
from .report import write_report

LOCAL_CONFIG = "config.local.yaml"   # tu copia personal: git la ignora, así un git pull nunca choca con ella


def _cfg(args, **extra):
    path = args.config
    if path == "config.yaml" and Path(LOCAL_CONFIG).exists():
        path = LOCAL_CONFIG
    elif path == "config.yaml" and not Path(path).exists():
        path = None
    over = dict(extra)
    for flag in ("input", "output"):
        value = getattr(args, flag, None)
        if value is not None and not value.strip():
            # Pasa con '--input "$M"' si $M no está definida: sin esto se usaba en silencio la carpeta de la config.
            raise ConfigError(f'--{flag} está vacío. ¿Definiste la variable de la carpeta en esta sesión de Termux?')
    if getattr(args, "input", None):
        over["input_dir"] = args.input
    if getattr(args, "output", None):
        over["output_dir"] = args.output
    return load_config(path, **over)


def _confirm(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        print("Se necesita confirmación y no hay teclado: usa --yes para confirmar.")
        return False
    return input(f"{question} Escribe SI para continuar: ").strip().upper() == "SI"


def _summary(plan: Plan, results, groups, errors) -> Counter:
    c = Counter(a.type.value for a in plan.actions)
    meta = Counter(r.status for r in results)
    print(f"\nPistas leídas: {sum(c[k] for k in ('copy', 'quarantine', 'skip'))} | ilegibles: {len(errors)}"
          f" | grupos de duplicados: {len(groups)}")
    print(f"Biblioteca: {c['copy']} copias | cuarentena: {c['quarantine']} | omitidas: {c['skip']}")
    print(f"Metadata: {c['tag']} con etiquetas nuevas, {c['cover']} con carátula"
          + (f" | {meta['review']} para revisar a mano" if meta["review"] else ""))
    return c


def _preview(plan: Plan, out: Path, limit: int = 8) -> None:
    copies = [a for a in plan.actions if a.type == ActionType.COPY]
    if copies:
        print("\nEjemplos de cómo quedará:")
        for a in copies[:limit]:
            print(f"  {a.source.name}  ->  {a.target.relative_to(out)}")
        if len(copies) > limit:
            print(f"  ... y {len(copies) - limit} más (ver el reporte)")


def organize(argv) -> int:
    ap = argparse.ArgumentParser(prog="simply-music", description="Organiza una biblioteca MP3 en copias limpias.")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--input", help="carpeta con la música (solo lectura)")
    ap.add_argument("--output", help="carpeta donde se crea la biblioteca limpia")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="solo simular (es lo predeterminado)")
    mode.add_argument("--apply", action="store_true", help="crear las copias de verdad")
    ap.add_argument("--offline", action="store_true", help="metadata solo desde la caché")
    ap.add_argument("--no-metadata", action="store_true", help="no buscar metadata ni carátulas")
    ap.add_argument("--yes", action="store_true", help="no pedir confirmación")
    ap.add_argument("--report", help="ruta del reporte CSV (por defecto en output_dir)")
    args = ap.parse_args(argv)

    try:
        cfg = _cfg(args, network={"offline": True} if args.offline else None,
                   metadata={"enabled": False} if args.no_metadata else None)
        tracks, errors, groups, plan, results = analyze(cfg, progress=True)
        build_library_plan(tracks, groups, plan, cfg)
    except (ConfigError, LayoutError) as e:
        print(f"Error de configuración: {e}")
        return 2
    except (FileNotFoundError, PermissionError) as e:
        print(f"No puedo leer la música: {e}")
        print("En Termux: corre `termux-setup-storage` y revisa input_dir.")
        return 2
    except KeyboardInterrupt:
        print("\nInterrumpido antes de copiar nada. Lo consultado quedó en la caché.")
        return 130

    out: Path = cfg["output_dir"]
    counts = _summary(plan, results, groups, errors)
    _preview(plan, out)
    report = Path(args.report).expanduser() if args.report else out / cfg["logging"]["report_csv"]
    write_report(report, plan, results, errors)
    print(f"\nReporte: {report}")

    if not args.apply:
        print("\nSIMULACIÓN: no se copió nada. Revisa el reporte y, si te gusta, repite con --apply.")
        return 0
    if not counts["copy"] and not counts["quarantine"]:
        print("\nNada que copiar.")
        return 0
    try:
        need, free = check_space(plan, out)
    except ExecutionError as e:
        print(f"\n{e}")
        return 1
    print(f"\nSe copiarán {counts['copy'] + counts['quarantine']} archivos ({need / 1e6:.0f} MB) a {out}."
          f" Libre: {free / 1e6:.0f} MB. Tu carpeta original no se modifica.")
    if not _confirm("¿Continuar?", args.yes):
        print("Cancelado. No se copió nada.")
        return 1
    ex = Executor(cfg)
    try:
        s = ex.run(plan, progress=lambda i, n: print(f"\rCopiando {i}/{n}", end="", file=sys.stderr, flush=True))
    except KeyboardInterrupt:
        print(f"\nInterrumpido. Lo copiado hasta ahora está anotado en la corrida {ex.run_id}; "
              "si repites el comando, continúa donde quedó.")
        return 130
    print(file=sys.stderr)
    print(f"\nCorrida {s.run_id}: " + ", ".join(f"{k}: {v}" for k, v in sorted(s.counts.items())))
    for src, msg in s.errors[:10]:
        print(f"  error: {Path(src).name}: {msg}")
    print(f"Registro: {out / cfg['logging']['audit_log']}")
    print(f'Para deshacer: simply-music undo {s.run_id} --output "{out}" --apply')
    return 1 if s.errors else 0


def runs_cmd(argv) -> int:
    ap = argparse.ArgumentParser(prog="simply-music runs")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--output")
    args = ap.parse_args(argv)
    try:
        runs = list_runs(_cfg(args))
    except ConfigError as e:
        print(f"Error de configuración: {e}")
        return 2
    if not runs:
        print("No hay corridas registradas.")
    for r in runs:
        print(f"{r['run']}  {r['ts']}  archivos: {r['files']}" + ("  (deshecha)" if r["undone"] else ""))
    return 0


def undo_cmd(argv) -> int:
    ap = argparse.ArgumentParser(prog="simply-music undo")
    ap.add_argument("run_id")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--output")
    ap.add_argument("--apply", action="store_true", help="mover de verdad a la papelera")
    ap.add_argument("--yes", action="store_true")
    args = ap.parse_args(argv)
    try:
        cfg = _cfg(args)
        preview = undo(cfg, args.run_id, apply=False)
    except ConfigError as e:
        print(f"Error de configuración: {e}")
        return 2
    except ExecutionError as e:
        print(e)
        return 1
    for path, status in preview:
        print(f"  {status}: {path}")
    movable = sum(s == "se movería a la papelera" for _, s in preview)
    if not args.apply:
        print(f"\nSIMULACIÓN: {movable} archivos se moverían a la papelera. Repite con --apply.")
        return 0
    if not movable or not _confirm(f"Mover {movable} archivos a la papelera?", args.yes):
        print("No se movió nada.")
        return 0
    done = undo(cfg, args.run_id, apply=True)
    print(f"Movidos: {sum(s == 'movido a la papelera' for _, s in done)}. "
          "Nada se borró: están en la carpeta _simply_music_papelera de la salida.")
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "undo":
        return undo_cmd(argv[1:])
    if argv and argv[0] == "runs":
        return runs_cmd(argv[1:])
    return organize(argv)


if __name__ == "__main__":
    raise SystemExit(main())
