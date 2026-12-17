"""Carga config.yaml sobre los valores por defecto y valida lo peligroso."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

DEFAULTS: dict = {
    "input_dir": "~/storage/shared/Music",
    "output_dir": "~/storage/shared/Music_Organizada",
    "dry_run": True,
    "exclude": ["*Curator Message*"],   # nombres de archivo que no son canciones (mensajes de Pandora)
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
    "network": {
        "contact": "",            # obligatorio para conectarse: email o URL real
        "offline": False,
        "timeout_s": 10,
        "retries": 3,             # MusicBrainz responde 503 cuando está ocupado
        "backoff_s": 1.0,
        "rate_limits_s": {"musicbrainz.org": 1.1, "itunes.apple.com": 3.1,
                          "coverartarchive.org": 0.5},
    },
    "cache": {"dir": "~/.cache/simply-music", "ttl_days": 30},
    "metadata": {
        "enabled": True,
        "providers": ["itunes", "musicbrainz"],
        "itunes_country": "US",
        "overwrite_fields": [],   # vacío = solo rellenar lo que falta
        "min_match_score": 0.85,  # desde aquí se propone el cambio
        "review_min_score": 0.60, # entre este y el anterior: solo a revisión manual
    },
    "artwork": {"enabled": True, "max_px": 1000, "min_px": 300, "max_bytes": 10_000_000,
                "embed": True, "save_cover_jpg": True, "replace_existing": False},
    "logging": {"audit_log": "simply_music_audit.jsonl",
                "report_csv": "simply_music_report.csv"},
}

PRIORITY_KEYS = {"bitrate", "size", "mtime", "path"}
PROVIDERS = {"itunes", "musicbrainz"}
TAG_FIELDS = {"title", "artist", "album", "album_artist", "year", "track_no", "genre"}


class ConfigError(ValueError):
    pass


def _merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def _inside(a: Path, b: Path) -> bool:
    return a == b or b in a.parents


def load_config(path: str | Path | None = None, **overrides) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if path:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if "<<<<<<<" in text or ">>>>>>>" in text:
            raise ConfigError(f"{path} tiene marcas de conflicto de git (<<<<<<< / >>>>>>>). "
                              "Resuélvelo o recupera el archivo con: git checkout HEAD -- config.yaml")
        try:
            data = yaml.safe_load(text) or {}
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            where = f" (línea {mark.line + 1}, columna {mark.column + 1})" if mark else ""
            raise ConfigError(f"{path} no es YAML válido{where}: {getattr(e, 'problem', e)}") from e
        if not isinstance(data, dict):
            raise ConfigError(f"{path} debe contener opciones (clave: valor)")
        _merge(cfg, data)
    _merge(cfg, {k: v for k, v in overrides.items() if v is not None})

    cfg["input_dir"] = Path(cfg["input_dir"]).expanduser().resolve()
    cfg["output_dir"] = Path(cfg["output_dir"]).expanduser().resolve()
    cfg["cache"]["dir"] = Path(cfg["cache"]["dir"]).expanduser().resolve()
    _validate(cfg)
    return cfg


def _validate(cfg: dict) -> None:
    src, dst = cfg["input_dir"], cfg["output_dir"]
    # Regla de oro: la salida nunca puede ser ni estar dentro del origen (ni al revés).
    if _inside(dst, src) or _inside(src, dst):
        raise ConfigError(f"output_dir ({dst}) no puede coincidir ni anidarse con input_dir ({src})")
    if _inside(cfg["cache"]["dir"], src):
        raise ConfigError("cache.dir no puede estar dentro de input_dir (la carpeta original es de solo lectura)")
    if cfg["artists"]["collaborations"] not in ("primary", "separate"):
        raise ConfigError("artists.collaborations debe ser 'primary' o 'separate'")
    if cfg["duplicates"]["action"] not in ("quarantine", "report_only"):
        raise ConfigError("duplicates.action debe ser 'quarantine' o 'report_only'")
    bad = set(cfg["duplicates"]["keep_priority"]) - PRIORITY_KEYS
    if bad:
        raise ConfigError(f"keep_priority tiene claves desconocidas: {sorted(bad)}")

    m = cfg["metadata"]
    if set(m["providers"]) - PROVIDERS:
        raise ConfigError(f"metadata.providers solo admite {sorted(PROVIDERS)}")
    if set(m["overwrite_fields"]) - TAG_FIELDS:
        raise ConfigError(f"metadata.overwrite_fields solo admite {sorted(TAG_FIELDS)}")
    if not 0 < m["review_min_score"] <= m["min_match_score"] <= 1:
        raise ConfigError("se requiere 0 < review_min_score <= min_match_score <= 1")
    a = cfg["artwork"]
    if not 0 < a["min_px"] <= a["max_px"]:
        raise ConfigError("artwork: se requiere 0 < min_px <= max_px")
    if cfg["cache"]["ttl_days"] < 0 or cfg["network"]["retries"] < 0:
        raise ConfigError("cache.ttl_days y network.retries no pueden ser negativos")


def require_contact(cfg: dict) -> str:
    """MusicBrainz exige un contacto real en el User-Agent. Solo se exige al conectarse."""
    contact = str(cfg["network"]["contact"] or "").strip()
    placeholder = not contact or any(x in contact.lower() for x in ("ejemplo", "example", "tu@", "your@"))
    if placeholder:
        raise ConfigError("network.contact está vacío o es de ejemplo. Pon tu email o URL real "
                          "en config.yaml, o usa network.offline: true")
    return contact
