"""Carga config.yaml sobre los valores por defecto y valida lo peligroso."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

DEFAULTS: dict = {
    "input_dir": "~/storage/shared/Music",
    "output_dir": "~/storage/shared/Music_Organizada",
    "dry_run": True,
    "duplicates": {
        "exact": True, "similar": True, "duration_tolerance_s": 2,
        "keep_priority": ["bitrate", "size", "mtime", "path"],
        "action": "quarantine", "quarantine_dir": "_duplicates_quarantine",
    },
    "artists": {
        "collaborations": "primary",
        "separators": [" feat. ", " ft. ", " featuring ", " & ", ", ", " x "],
        "keep_accents": True, "aliases": {},
    },
    "layout": {
        "with_album": "{artist}/{album}/{track:02d} - {title}.mp3",
        "without_album": "{artist}/{artist} - {title}.mp3",
        "unknown_artist": "Artista Desconocido",
    },
    "metadata": {
        "enabled": True, "providers": ["itunes", "musicbrainz"],
        "only_fill_missing": True, "min_match_score": 0.85,
        "cache_file": ".simply_music_cache.json", "rate_limit_s": 1.1,
        "user_agent": "SimplyMusic/0.1 (contacto@ejemplo.com)",
    },
    "artwork": {"enabled": True, "size_px": 1000, "embed": True,
                "save_cover_jpg": True, "replace_existing": False},
    "logging": {"audit_log": "simply_music_audit.jsonl",
                "report_csv": "simply_music_report.csv"},
}

PRIORITY_KEYS = {"bitrate", "size", "mtime", "path"}


class ConfigError(ValueError):
    pass


def _merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load_config(path: str | Path | None = None, **overrides) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if path:
        with open(path, encoding="utf-8") as f:
            _merge(cfg, yaml.safe_load(f) or {})
    _merge(cfg, {k: v for k, v in overrides.items() if v is not None})

    cfg["input_dir"] = Path(cfg["input_dir"]).expanduser().resolve()
    cfg["output_dir"] = Path(cfg["output_dir"]).expanduser().resolve()
    _validate(cfg)
    return cfg


def _validate(cfg: dict) -> None:
    src, dst = cfg["input_dir"], cfg["output_dir"]
    # Regla de oro: la salida nunca puede ser ni estar dentro del origen (ni al revés).
    if src == dst or src in dst.parents or dst in src.parents:
        raise ConfigError(f"output_dir ({dst}) no puede coincidir ni anidarse con input_dir ({src})")
    if cfg["artists"]["collaborations"] not in ("primary", "separate"):
        raise ConfigError("artists.collaborations debe ser 'primary' o 'separate'")
    if cfg["duplicates"]["action"] not in ("quarantine", "report_only"):
        raise ConfigError("duplicates.action debe ser 'quarantine' o 'report_only'")
    bad = set(cfg["duplicates"]["keep_priority"]) - PRIORITY_KEYS
    if bad:
        raise ConfigError(f"keep_priority tiene claves desconocidas: {sorted(bad)}")
