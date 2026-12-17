"""Limpieza de texto, unificación de artistas y nombres seguros para rutas."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict

from .models import Track

_SPACES = re.compile(r"\s+")
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')   # prohibidos en FAT/exFAT (tarjetas SD) y Windows
_FEAT_PAREN = re.compile(r"\s*[(\[](?:feat\.?|ft\.?|featuring|with|con)\s[^)\]]*[)\]]", re.I)


def clean(text: str | None) -> str:
    """Quita espacios extra y unifica la forma Unicode (é compuesta vs e + tilde)."""
    return _SPACES.sub(" ", unicodedata.normalize("NFC", text or "")).strip()


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def key(text: str | None) -> str:
    """Clave para comparar: sin tildes, sin mayúsculas, sin puntuación."""
    return " ".join(re.findall(r"\w+", strip_accents(clean(text).casefold())))


def title_key(title: str | None) -> str:
    """'Canción (feat. X)' y 'Canción' son la misma canción para buscar duplicados."""
    return key(_FEAT_PAREN.sub("", clean(title)))


_COLON = re.compile(r"\s*:\s*")


def safe_path_part(text: str, max_len: int = 120) -> str:
    """Nombre válido en Android/SD. 'Disco: En vivo' -> 'Disco - En vivo' (los ':' no se permiten)."""
    out = _INVALID.sub("_", _COLON.sub(" - ", clean(text)))[:max_len].rstrip(" .")
    return out or "_"


def _splitter(separators: list[str]) -> re.Pattern:
    return re.compile("|".join(re.escape(s) for s in separators), re.I)


def primary_artist(artist: str, separators: list[str], aliases: dict[str, str]) -> str:
    """'Bad Bunny feat. Drake' -> 'Bad Bunny'. Un alias exacto gana antes de partir el nombre,
    así 'Earth, Wind & Fire' no se corta en la coma."""
    full = clean(_FEAT_PAREN.sub("", clean(artist)))
    if key(full) in aliases:
        return aliases[key(full)]
    first = clean(_splitter(separators).split(full, maxsplit=1)[0]) or full
    return aliases.get(key(first), first)


def guess_from_filename(stem: str) -> tuple[str | None, str]:
    """'01 - Artista - Título' / 'Artista - Título' -> (artista, título). Solo si faltan etiquetas."""
    parts = [p for p in (clean(x) for x in stem.split(" - ")) if p]
    if parts and parts[0].isdigit():
        parts = parts[1:]
    if len(parts) >= 2:
        return parts[0], " - ".join(parts[1:])
    return None, clean(stem)


def _best_variant(variants: Counter) -> str:
    # Más frecuente; empate -> la que tiene tildes, luego la que no está toda en MAYÚSCULAS ni toda en
    # minúsculas ("Bad Bunny" antes que "BAD BUNNY" o "bad bunny"), luego más mayúsculas, luego alfabético.
    return min(variants, key=lambda v: (-variants[v],
                                        -sum(not c.isascii() for c in v),
                                        v.isupper() or v.islower(),
                                        -sum(c.isupper() for c in v), v))


def normalize_tracks(tracks: list[Track], cfg: dict) -> None:
    """Rellena norm_artist / norm_title. No toca las etiquetas del archivo (eso es Fase 3/4)."""
    a = cfg["artists"]
    unknown = cfg["layout"]["unknown_artist"]
    aliases = {key(k): v for k, v in a["aliases"].items()}

    names: list[str | None] = []
    for t in tracks:
        artist, title = t.artist, t.title
        if not artist or not title:
            g_artist, g_title = guess_from_filename(t.path.stem)
            artist, title = artist or g_artist, title or g_title
        t.norm_title = clean(title)
        if not artist:
            names.append(None)
            continue
        name = primary_artist(artist, a["separators"], aliases) if a["collaborations"] == "primary" \
            else aliases.get(key(artist), clean(artist))
        names.append(name if a["keep_accents"] else strip_accents(name))

    variants: dict[str, Counter] = defaultdict(Counter)
    for n in names:
        if n:
            variants[key(n)][n] += 1
    canonical = {k: _best_variant(c) for k, c in variants.items()}

    for t, n in zip(tracks, names, strict=True):
        t.norm_artist = canonical[key(n)] if n else unknown
