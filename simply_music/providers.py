"""Proveedores de metadata: iTunes Search API (primario) y MusicBrainz (secundario).
La carátula de MusicBrainz viene de Cover Art Archive."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from .cache import JsonCache
from .http import HttpClient, OfflineError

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
        hit, value = self.cache.get(key)
        if not hit and self.http.offline:
            hit, value = self.cache.get(key, allow_expired=True)   # sin red, mejor viejo que nada
            if not hit:
                raise OfflineError(key)
        if not hit:
            value = [asdict(c) for c in fetch()]
            self.cache.set(key, value)                            # también guarda "sin resultados"
        return [Candidate(**c) for c in value]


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
        for r in (data or {}).get("results", []):
            if r.get("wrapperType") != "track" or r.get("kind") != "song" or not r.get("trackName"):
                continue
            art = r.get("artworkUrl100") or ""
            out.append(Candidate(
                source="itunes",
                title=r["trackName"],
                artist=r.get("artistName"),
                album=r.get("collectionName"),
                album_artist=r.get("collectionArtistName") or r.get("artistName"),
                year=(r.get("releaseDate") or "")[:4] or None,
                track_no=_int(r.get("trackNumber")),
                genre=r.get("primaryGenreName"),
                duration_s=r["trackTimeMillis"] / 1000 if r.get("trackTimeMillis") else None,
                # Apple sirve cualquier tamaño cambiando el sufijo de la URL.
                artwork_url=re.sub(r"\d+x\d+bb", "1000x1000bb", art) if art else None,
                source_id=str(r.get("trackId") or ""),
            ))
        return out


_LUCENE = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')


def _lucene(text: str) -> str:
    return _LUCENE.sub(r"\\\1", text)


def _credit(credits) -> str | None:
    if not credits:
        return None
    return "".join(c.get("name", "") + c.get("joinphrase", "") for c in credits).strip() or None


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
        for rec in (data or {}).get("recordings", []):
            if not rec.get("title"):
                continue
            artist = _credit(rec.get("artist-credit"))
            length = rec.get("length")
            releases = rec.get("releases") or [None]
            # Primero las ediciones oficiales; una grabación sale en varios discos.
            releases.sort(key=lambda r: 0 if r and r.get("status") == "Official" else 1)
            for rel in releases[:cls.releases_per_recording]:
                rel = rel or {}
                track_no = None
                for medium in rel.get("media") or []:
                    tracks = medium.get("track") or medium.get("tracks") or []
                    if tracks:
                        track_no = _int(tracks[0].get("number"))
                        break
                out.append(Candidate(
                    source="musicbrainz",
                    title=rec["title"],
                    artist=artist,
                    album=rel.get("title"),
                    album_artist=_credit(rel.get("artist-credit")),
                    year=(rel.get("date") or rec.get("first-release-date") or "")[:4] or None,
                    track_no=track_no,
                    genre=None,   # las etiquetas de MusicBrainz son de la comunidad, poco fiables como género
                    duration_s=length / 1000 if length else None,
                    artwork_url=CAA_URL.format(rel["id"]) if rel.get("id") else None,
                    source_id=rec.get("id"),
                ))
        return out
