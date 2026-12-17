"""Fase 3: busca metadata y carátula y las deja como ACCIONES PROPUESTAS en el Plan.
No escribe en ningún MP3. Los cambios se aplican en la Fase 4, sobre copias."""
from __future__ import annotations

from dataclasses import dataclass, field

from .artwork import ArtworkError, ArtworkFetcher
from .cache import JsonCache
from .http import HttpClient, HttpError, OfflineError
from .matching import score
from .models import Action, ActionType, Plan, Track
from .normalize import clean, key
from .providers import Candidate, ITunesProvider, MusicBrainzProvider, Query

FIELDS = ("title", "artist", "album", "album_artist", "year", "track_no", "genre")
AMBIGUITY_GAP = 0.02
SAVE_EVERY = 25   # si Android cierra Termux a mitad, se pierde como mucho este número de consultas


@dataclass
class MatchResult:
    track: Track
    status: str          # matched | review | no_match | no_query | offline | error | skipped
    score: float = 0.0
    candidate: Candidate | None = None
    alternatives: list[tuple[float, Candidate]] = field(default_factory=list)
    message: str = ""


def query_for(t: Track, unknown_artist: str) -> Query:
    artist = t.artist or (t.norm_artist if t.norm_artist not in (None, unknown_artist) else None)
    return Query(title=clean(t.title or t.norm_title), artist=clean(artist) or None,
                 album=t.album, album_artist=t.album_artist, duration_s=t.duration_s or None)


def propose_tags(t: Track, c: Candidate, overwrite: set[str]) -> dict[str, list]:
    """Solo campos vacíos, salvo los que el usuario autorizó en overwrite_fields."""
    changes = {}
    for f in FIELDS:
        new = getattr(c, f)
        if new in (None, ""):
            continue
        new = new if isinstance(new, int) else clean(str(new))   # NFC: conserva tildes y ñ
        old = getattr(t, f)
        if old in (None, ""):
            changes[f] = [None, new]
        elif f in overwrite and str(old) != str(new):
            changes[f] = [old, new]
    return changes


class Enricher:
    def __init__(self, cfg: dict, http: HttpClient, cache: JsonCache, artwork: ArtworkFetcher):
        self.cfg = cfg
        m = cfg["metadata"]
        self.min_score, self.review_score = m["min_match_score"], m["review_min_score"]
        self.overwrite = set(m["overwrite_fields"])
        self.separators = cfg["artists"]["separators"]
        self.unknown = cfg["layout"]["unknown_artist"]
        self.cache, self.artwork = cache, artwork
        built = {"itunes": lambda: ITunesProvider(http, cache, m["itunes_country"]),
                 "musicbrainz": lambda: MusicBrainzProvider(http, cache)}
        self.providers = [built[name]() for name in m["providers"]]

    @classmethod
    def from_config(cls, cfg: dict, http: HttpClient | None = None) -> "Enricher":
        http = http or HttpClient.from_config(cfg)
        cache = JsonCache(cfg["cache"]["dir"] / "metadata.json", cfg["cache"]["ttl_days"] * 86400)
        return cls(cfg, http, cache, ArtworkFetcher.from_config(cfg, http))

    def _ambiguous(self, t: Track, ranked: list[tuple[float, Candidate]]) -> bool:
        """Dos resultados casi empatados que cambiarían las etiquetas de forma distinta."""
        best_score, best = ranked[0]
        mine = propose_tags(t, best, self.overwrite)
        return any(s >= best_score - AMBIGUITY_GAP and propose_tags(t, c, self.overwrite) != mine
                   for s, c in ranked[1:])

    def match(self, t: Track) -> MatchResult:
        q = query_for(t, self.unknown)
        if not q.title:
            return MatchResult(t, "no_query", message="sin título ni nombre de archivo útil")
        ranked: list[tuple[float, Candidate]] = []
        errors, offline = [], False
        for p in self.providers:
            try:
                found = p.search(q)
            except OfflineError:
                offline = True
                continue
            except HttpError as e:
                errors.append(f"{p.name}: {e}")
                continue
            ranked += [(score(q, c, self.separators), c) for c in found]
            ranked.sort(key=lambda x: -x[0])
            if ranked and ranked[0][0] >= self.min_score and not self._ambiguous(t, ranked):
                break   # el primario ya dio un resultado seguro: no se molesta al secundario
        if not ranked:
            status = "offline" if offline else "error" if errors else "no_match"
            return MatchResult(t, status, message="; ".join(errors))
        best_score, best = ranked[0]
        if best_score >= self.min_score and not self._ambiguous(t, ranked):
            status, msg = "matched", ""
        elif best_score >= self.review_score:
            status = "review"
            msg = "resultados empatados con datos distintos" if best_score >= self.min_score \
                else "confianza insuficiente"
        else:
            status, msg = "no_match", "ningún resultado se parece lo suficiente"
        return MatchResult(t, status, best_score, best, ranked[1:4], "; ".join(errors + [msg] if msg else errors))

    def _artwork_for(self, result: MatchResult):
        """Carátula del mejor resultado; si falla, de otro resultado seguro del mismo álbum."""
        options = [result.candidate] + [c for s, c in result.alternatives
                                        if s >= self.min_score and key(c.album) == key(result.candidate.album)]
        errors = []
        for c in options:
            if not c.artwork_url:
                continue
            try:
                return self.artwork.get(c.artwork_url), ""
            except (ArtworkError, HttpError, OfflineError) as e:
                errors.append(f"{c.source}: {e or 'sin conexión'}")
        return None, "; ".join(errors) or "sin carátula disponible"

    def enrich(self, tracks: list[Track], plan: Plan, skip: set | None = None,
               progress=None) -> list[MatchResult]:
        a = self.cfg["artwork"]
        results = []
        try:
            for i, t in enumerate(tracks, 1):
                if progress:
                    progress(i, len(tracks))
                if i % SAVE_EVERY == 0:
                    self.cache.save()
                wants_cover = a["enabled"] and (not t.has_cover or a["replace_existing"])
                wants_tags = any(getattr(t, f) in (None, "") for f in FIELDS) or bool(self.overwrite)
                if (skip and t.path in skip) or not (wants_cover or wants_tags):
                    results.append(MatchResult(t, "skipped"))
                    continue
                try:
                    r = self.match(t)
                except Exception as e:   # un dato raro en una pista no echa a perder horas de consultas
                    r = MatchResult(t, "error", message=f"error inesperado: {type(e).__name__}: {e}")
                results.append(r)
                if r.status != "matched":
                    continue
                reason = f"{r.candidate.source} ({r.score:.2f})"
                changes = propose_tags(t, r.candidate, self.overwrite)
                if changes:
                    plan.add(Action(ActionType.TAG, t.path, reason=reason, changes=changes))
                if wants_cover:
                    art, err = self._artwork_for(r)
                    if art:
                        plan.add(Action(ActionType.COVER, t.path, reason=reason, changes={
                            "image": str(art.path), "width": art.width, "height": art.height,
                            "sha256": art.sha256, "source_url": art.source_url,
                            "embed": a["embed"], "save_cover_jpg": a["save_cover_jpg"],
                            "replace_existing": t.has_cover and a["replace_existing"]}))
                    else:
                        r.message = (r.message + "; " if r.message else "") + "carátula: " + err
        finally:
            self.cache.save()   # aunque se corte a mitad, lo ya consultado no se repite
        return results
