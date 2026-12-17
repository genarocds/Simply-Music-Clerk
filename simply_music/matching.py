"""Puntuación de confianza (0–1) entre una pista local y un resultado de la API."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .normalize import key, title_key
from .providers import Candidate, Query


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


# "(2019 Remaster)", "[2014 Remaster]", "(2010 Remastered Version)", "- Remastered 2011", "(Original Version)":
# es la misma grabación; con la etiqueta, iTunes no la encuentra o el título deja de parecerse.
_REMASTER_TAG = re.compile(
    r"\s*(?:[(\[]\s*(?:\d{4}\s+)?(?:digital(?:ly)?\s+)?remaster(?:ed)?(?:\s+\d{4})?(?:\s+version)?\s*[)\]]"
    r"|[(\[]\s*original version\s*[)\]]"
    r"|\s+-\s+(?:\d{4}\s+)?remaster(?:ed)?(?:\s+\d{4})?(?:\s+version)?\s*$)", re.I)


def search_title(title: str | None) -> str | None:
    return _REMASTER_TAG.sub("", title).strip() if title else title


def title_sim(a: str | None, b: str | None) -> float:
    return _ratio(title_key(search_title(a)), title_key(search_title(b)))


def artist_sim(a: str | None, b: str | None, separators: list[str]) -> float:
    """'Bad Bunny feat. Drake' vs 'Bad Bunny & Drake': coinciden por el artista principal."""
    split = re.compile("|".join(re.escape(s) for s in separators), re.I)

    def first(x):
        return split.split(x or "", maxsplit=1)[0]

    return max(_ratio(key(a), key(b)), _ratio(key(first(a)), key(first(b))))


def duration_sim(a: float | None, b: float | None) -> float | None:
    if not a or not b:
        return None
    d = abs(a - b)
    return 1.0 if d <= 2 else 0.8 if d <= 5 else 0.4 if d <= 10 else 0.0


def score(q: Query, c: Candidate, separators: list[str]) -> float:
    t = title_sim(q.title, c.title)
    parts = [(0.5, t)]
    artist = q.artist or q.album_artist
    a = artist_sim(artist, c.artist, separators) if artist else None
    if a is not None:
        parts.append((0.3, a))
    d = duration_sim(q.duration_s, c.duration_s)
    if d is not None:
        parts.append((0.15, d))
    if q.album and c.album:
        parts.append((0.05, title_sim(q.album, c.album)))
    s = sum(w * v for w, v in parts) / sum(w for w, _ in parts)

    # Topes de seguridad: un buen promedio no tapa un fallo grave.
    if t < 0.7:
        s = min(s, 0.5)               # otro título
    if a is not None and a < 0.6:
        s = min(s, 0.5)               # otro artista
    if q.duration_s and c.duration_s and abs(q.duration_s - c.duration_s) > 15:
        s = min(s, 0.6)               # otra versión (en vivo, remix, extendida)
    if a is None:
        s = min(s, 0.8)               # solo título: nunca se aplica sin revisión
    return round(s, 3)


# ---------- Elegir la edición correcta entre resultados de la misma canción ----------

_EDITION = re.compile(r"\s*[(\[][^)\]]*\b(deluxe|bonus|remaster(ed)?|edition|edici[oó]n|version|versi[oó]n|"
                      r"expanded|anniversary|aniversario|special|especial)\b[^)\]]*[)\]]", re.I)
_SINGLE = re.compile(r"\s+-\s+(single|ep)\s*$", re.I)
_COMPILATION = re.compile(
    r"\b(greatest hits|grandes [eé]xitos|[eé]xitos|best of|lo mejor de|essentials?|collection|"
    r"colecci[oó]n|antolog[ií]a|compilation|recopilaci[oó]n|presents|vol\.?\s*\d+|(super|mega)?hits|"
    r"the very best|mix|the singles|singles (?:of|collection|box))\b", re.I)


def album_core(album: str | None) -> str:
    """'Barrio Fino (Deluxe Version)' y 'Barrio Fino - Single' -> 'Barrio Fino'."""
    return _SINGLE.sub("", _EDITION.sub("", album or "")).strip()


def album_sim(a: str | None, b: str | None) -> float:
    return _ratio(key(album_core(a)), key(album_core(b)))


_YEAR_IN_NAME = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")


def is_short_release(c: Candidate) -> bool:
    """Sencillo o EP: por el nombre, por el tipo de MusicBrainz o por tener menos de 5 pistas."""
    return (bool(_SINGLE.search(c.album or "")) or c.release_kind in ("single", "ep")
            or (c.track_count is not None and c.track_count < 5))


def is_reissue(c: Candidate) -> bool:
    """'VERANO GASOLINA 2024' con canción de 2004: el año del nombre no es el de la canción."""
    m = _YEAR_IN_NAME.search(c.album or "")
    return bool(m and (c.year or "").isdigit() and abs(int(m.group()) - int(c.year)) > 1)


# En el nombre de un DISCO basta la palabra ("Sirope Vivo", "MTV Unplugged", "Live at Wembley").
_LIVE_ALBUM = re.compile(r"\b(en vivo|vivo|live|en directo|directo|unplugged|ac[uú]stico|in concert|concierto)\b", re.I)
# En el título de una CANCIÓN solo cuenta como marca: "(En Vivo)", "- Live". Así "Vivo Por Ella" o
# "Live and Let Die" no se toman por versiones en vivo.
_LIVE_TITLE = re.compile(r"[(\[\-–]\s*(en vivo|live|en directo|unplugged|ac[uú]stico)\b", re.I)


def is_live_album(c: Candidate) -> bool:
    return c.live or bool(_LIVE_ALBUM.search(c.album or ""))


def is_live(c: Candidate) -> bool:
    """Disco en vivo ('Sirope Vivo', marcado Live por MusicBrainz) o versión en vivo ('Canción (En Vivo)')."""
    return is_live_album(c) or bool(_LIVE_TITLE.search(c.title or ""))


def wants_live(title: str | None) -> bool:
    """La pista misma es una versión en vivo: entonces un disco en vivo es lo correcto."""
    return bool(_LIVE_TITLE.search(title or ""))


def is_compilation(c: Candidate) -> bool:
    # " / " une varios discos en un paquete ("Enema of the State / Take Off Your Pants and Jacket")
    return c.compilation or bool(_COMPILATION.search(c.album or "")) or " / " in (c.album or "")


def preference(c: Candidate, live_ok: bool = False) -> tuple:
    """Entre resultados empatados: álbum de estudio antes que recopilatorio, de estudio antes que en vivo
    (salvo que la pista sea en vivo), álbum antes que sencillo/EP (aunque el álbum sea una remasterización),
    original antes que reedición, edición normal antes que Deluxe/Bonus y, por último, la publicación más antigua."""
    year = int(c.year) if (c.year or "").isdigit() else 9999
    return (is_compilation(c), is_live_album(c) != live_ok, is_short_release(c), is_reissue(c),
            bool(_EDITION.search(c.album or "")), year)
