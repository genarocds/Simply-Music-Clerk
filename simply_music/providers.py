"""Proveedores de metadata: iTunes Search API (primario) y MusicBrainz (secundario).
La carátula de MusicBrainz viene de Cover Art Archive."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, fields

from .cache import JsonCache
from .http import HttpClient, OfflineError
from .normalize import key

VARIOUS_ARTISTS = {"various artists", "varios artistas", "artistas varios", "various", "va"}

ITUNES_URL = "https://itunes.apple.com/search"
MB_URL = "https://musicbrainz.org/ws/2/recording"
CAA_URL = "https://coverartarchive.org/release/{}/front-1200"


@dataclass
class Query:
    title: str
    artist: str | None = None
    album: str | None = None
    album_artist: str | None = None
    duration_s: float | None = None


@dataclass
class Candidate:
    source: str
    title: str
    artist: str | None = None
    album: str | None = None
    album_artist: str | None = None
    year: str | None = None
    track_no: int | None = None
    genre: str | None = None
    duration_s: float | None = None
    artwork_url: str | None = None
    source_id: str | None = None
    compilation: bool = False   # el proveedor lo marca como recopilatorio
    track_count: int | None = None   # pistas del disco: un sencillo o EP tiene pocas
    release_kind: str | None = None  # album | single | ep (MusicBrainz)
    first_year: str | None = None    # primera publicación de la GRABACIÓN (MusicBrainz)
    live: bool = False               # el proveedor lo marca como disco en vivo


_FIELDS = {f.name for f in fields(Candidate)}
BAD_ITEM = (TypeError, ValueError, AttributeError, KeyError)   # un resultado raro se salta, no tumba la búsqueda


def _seconds(ms) -> float | None:
    try:
        return float(ms) / 1000 if ms else None
    except (TypeError, ValueError):
        return None


def _from_cache(value) -> list[Candidate] | None:
    """Valida lo leído de la caché; None = inservible, hay que volver a consultar."""
    if not isinstance(value, list) or not all(isinstance(c, dict) and set(c) <= _FIELDS for c in value):
        return None
    try:
        return [Candidate(**c) for c in value]
    except TypeError:
        return None


def _int(v) -> int | None:
    try:
        return int(str(v).split("/")[0])
    except (TypeError, ValueError):
        return None


class _Provider:
    name = ""

    def __init__(self, http: HttpClient, cache: JsonCache, limit: int = 10):
        self.http, self.cache, self.limit = http, cache, limit

    def _cached(self, key: str, fetch) -> list[Candidate]:
        hit, value = self.cache.get(key, allow_expired=self.http.offline)   # sin red, mejor viejo que nada
        found = _from_cache(value) if hit else None
        if found is not None:
            return found
        if self.http.offline:
            raise OfflineError(key)
        found = fetch()
        self.cache.set(key, [asdict(c) for c in found])   # también guarda "sin resultados"
        return found


class ITunesProvider(_Provider):
    name = "itunes"

    def __init__(self, http, cache, country: str = "US", limit: int = 10):
        super().__init__(http, cache, limit)
        self.country = country

    def search(self, q: Query) -> list[Candidate]:
        term = " ".join(x for x in (q.artist or q.album_artist, q.title) if x)
        params = {"term": term, "media": "music", "entity": "song",
                  "limit": self.limit, "country": self.country}
        key = "itunes:" + json.dumps(params, sort_keys=True, ensure_ascii=False)
        return self._cached(key, lambda: self.parse(self.http.get_json(ITUNES_URL, params)))

    @staticmethod
    def parse(data: dict) -> list[Candidate]:
        out = []
        results = data.get("results") if isinstance(data, dict) else None
        for r in results if isinstance(results, list) else []:
            try:
                c = ITunesProvider._one(r)
            except BAD_ITEM:
                continue
            if c:
                out.append(c)
        return out

    @staticmethod
    def _one(r: dict) -> Candidate | None:
        if r.get("wrapperType") != "track" or r.get("kind") != "song" or not r.get("trackName"):
            return None
        art = str(r.get("artworkUrl100") or "")
        return Candidate(
                source="itunes",
            title=str(r["trackName"]),
            artist=r.get("artistName"),
            album=r.get("collectionName"),
            album_artist=r.get("collectionArtistName") or r.get("artistName"),
            year=str(r.get("releaseDate") or "")[:4] or None,
            track_no=_int(r.get("trackNumber")),
            genre=r.get("primaryGenreName"),
            duration_s=_seconds(r.get("trackTimeMillis")),
            # Apple sirve cualquier tamaño cambiando el sufijo de la URL.
            artwork_url=re.sub(r"\d+x\d+bb", "1000x1000bb", art) if art.startswith("https://") else None,
            source_id=str(r.get("trackId") or ""),
            compilation=key(r.get("collectionArtistName")) in VARIOUS_ARTISTS,
            track_count=_int(r.get("trackCount")),
        )


_LUCENE = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')


def _lucene(text: str) -> str:
    return _LUCENE.sub(r"\\\1", text)


def _credit(credits) -> str | None:
    if not isinstance(credits, list):
        return None
    return "".join(str(c.get("name", "")) + str(c.get("joinphrase", ""))
                   for c in credits if isinstance(c, dict)).strip() or None


class MusicBrainzProvider(_Provider):
    name = "musicbrainz"
    releases_per_recording = 3

    def search(self, q: Query) -> list[Candidate]:
        query = f'recording:"{_lucene(q.title)}"'
        artist = q.artist or q.album_artist
        if artist:
            query += f' AND artist:"{_lucene(artist)}"'
        params = {"query": query, "fmt": "json", "limit": self.limit}
        key = "musicbrainz:" + json.dumps(params, sort_keys=True, ensure_ascii=False)
        return self._cached(key, lambda: self.parse(self.http.get_json(MB_URL, params)))

    @classmethod
    def parse(cls, data: dict) -> list[Candidate]:
        out = []
        recordings = data.get("recordings") if isinstance(data, dict) else None
        for rec in recordings if isinstance(recordings, list) else []:
            try:
                out += cls._one(rec)
            except BAD_ITEM:
                continue
        return out

    @classmethod
    def _one(cls, rec: dict) -> list[Candidate]:
        if not rec.get("title"):
            return []
        artist = _credit(rec.get("artist-credit"))
        length = _seconds(rec.get("length"))
        releases = [r for r in rec.get("releases") or [] if isinstance(r, dict)] or [{}]
        # Primero las ediciones oficiales; una grabación sale en varios discos.
        releases.sort(key=lambda r: 0 if r.get("status") == "Official" else 1)
        out = []
        for rel in releases[:cls.releases_per_recording]:
            track_no = None
            for medium in rel.get("media") or []:
                tracks = medium.get("track") or medium.get("tracks") or []
                if tracks:
                    track_no = _int(tracks[0].get("number"))
                    break
            mbid = str(rel.get("id") or "")
            group = rel.get("release-group") if isinstance(rel.get("release-group"), dict) else {}
            album_artist = _credit(rel.get("artist-credit"))
            out.append(Candidate(
                source="musicbrainz",
                title=str(rec["title"]),
                artist=artist,
                album=rel.get("title"),
                album_artist=album_artist,
                year=str(rel.get("date") or rec.get("first-release-date") or "")[:4] or None,
                track_no=track_no,
                genre=None,   # las etiquetas de MusicBrainz son de la comunidad, poco fiables como género
                duration_s=length,
                # El id va en la URL: solo se acepta con forma de MBID (evita URLs armadas con texto raro).
                artwork_url=CAA_URL.format(mbid) if re.fullmatch(r"[0-9a-f-]{36}", mbid) else None,
                source_id=rec.get("id"),
                compilation="Compilation" in (group.get("secondary-types") or [])
                            or key(album_artist) in VARIOUS_ARTISTS,
                track_count=_int(rel.get("track-count")),
                live="Live" in (group.get("secondary-types") or []),
                release_kind=str(group.get("primary-type") or "").lower() or None,
                first_year=str(rec.get("first-release-date") or "")[:4] or None,
            ))
        return out
