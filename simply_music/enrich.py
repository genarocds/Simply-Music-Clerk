"""Fase 3: busca metadata y carátula y las deja como ACCIONES PROPUESTAS en el Plan.
No escribe en ningún MP3. Los cambios se aplican en la Fase 4, sobre copias."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

from .artwork import ArtworkError, ArtworkFetcher
from .cache import JsonCache, atomic_write_bytes
from .http import HttpClient, HttpError, OfflineError
from .matching import (
    album_sim,
    is_compilation,
    is_live,
    is_reissue,
    is_short_release,
    preference,
    score,
    search_title,
    wants_live,
)
from .models import Action, ActionType, Plan, Track
from .normalize import clean
from .providers import Candidate, ITunesProvider, MusicBrainzProvider, Query

FIELDS = ("title", "artist", "album", "album_artist", "year", "track_no", "genre")
CHOICES_FILE = "simply_music_choices.json"   # en output_dir: lo que el usuario eligió al revisar
CANDIDATE_FIELDS = {f.name for f in fields(Candidate)}


def choice_key(cfg: dict, path: Path) -> str | None:
    try:
        return Path(path).resolve().relative_to(cfg["input_dir"]).as_posix()
    except ValueError:   # fuera de input_dir: no hay elección posible
        return None


def load_choices(cfg: dict) -> dict:
    p = cfg["output_dir"] / CHOICES_FILE
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        raise ValueError(f"no puedo leer tus elecciones ({p}): {err}") from err
    return data if isinstance(data, dict) else {}


def save_choice(cfg: dict, path: Path, choice: Candidate | str | None) -> None:
    """choice: un resultado (ese disco), "keep" (dejarla sin disco) o None (volver a decidir automáticamente)."""
    choices = load_choices(cfg)
    key = choice_key(cfg, path)
    if key is None:
        raise ValueError(f"{path} no está dentro de la carpeta de música")
    if choice is None:
        choices.pop(key, None)
    else:
        choices[key] = {"keep": True} if choice == "keep" else asdict(choice)
    cfg["output_dir"].mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(cfg["output_dir"] / CHOICES_FILE,
                       json.dumps(choices, ensure_ascii=False, indent=1).encode("utf-8"))
TRACK_FIELDS = ("title", "artist", "genre")   # no dependen de en qué disco salió la canción
AMBIGUITY_GAP = 0.02
SAME_ALBUM = 0.8
SAVE_EVERY = 25   # si Android cierra Termux a mitad, se pierde como mucho este número de consultas


@dataclass
class MatchResult:
    track: Track
    status: str          # matched | review | no_match | no_query | offline | error | skipped
    score: float = 0.0
    candidate: Candidate | None = None
    alternatives: list[tuple[float, Candidate]] = field(default_factory=list)
    message: str = ""
    track_only: bool = False   # la canción es segura pero el disco no: nada de álbum, año, pista ni carátula


def query_for(t: Track, unknown_artist: str) -> Query:
    artist = t.artist or (t.norm_artist if t.norm_artist not in (None, unknown_artist) else None)
    return Query(title=search_title(clean(t.title or t.norm_title)), artist=clean(artist) or None,
                 album=t.album, album_artist=t.album_artist, duration_s=t.duration_s or None)


def propose_tags(t: Track, c: Candidate, overwrite: set[str], fields=FIELDS) -> dict[str, list]:
    """Solo campos vacíos, salvo los que el usuario autorizó en overwrite_fields."""
    changes = {}
    for f in fields:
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
        self.choices = load_choices(cfg)

    @classmethod
    def from_config(cls, cfg: dict, http: HttpClient | None = None) -> Enricher:
        http = http or HttpClient.from_config(cfg)
        cache = JsonCache(cfg["cache"]["dir"] / "metadata.json", cfg["cache"]["ttl_days"] * 86400)
        return cls(cfg, http, cache, ArtworkFetcher.from_config(cfg, http))

    def _decide(self, t: Track, ranked: list[tuple[float, Candidate]]) -> MatchResult:
        """La puntuación dice si es la CANCIÓN correcta; aquí se decide si también es el DISCO correcto."""
        top, first = ranked[0]
        alts = ranked[1:4]
        if top < self.review_score:
            return MatchResult(t, "no_match", top, first, alts, "ningún resultado se parece lo suficiente")
        if top < self.min_score:
            return MatchResult(t, "review", top, first, alts, "confianza insuficiente")
        sure = [(s, c) for s, c in ranked if s >= self.min_score]

        track_only = False
        if t.album:   # el usuario ya dice en qué disco está: se busca ese disco
            same = [(s, c) for s, c in sure if album_sim(t.album, c.album) >= SAME_ALBUM]
            if same:
                sure = same
            else:
                track_only = True
        near = [(s, c) for s, c in sure if s >= sure[0][0] - AMBIGUITY_GAP]
        live_ok = wants_live(t.title or t.norm_title)
        near.sort(key=lambda x: (preference(x[1], live_ok), -x[0]))
        best_score, best = near[0]
        others = [x for x in ranked if x[1] is not best][:3]
        fields = TRACK_FIELDS if track_only else FIELDS

        if not track_only and is_compilation(best):
            return MatchResult(t, "review", best_score, best, others,
                               "solo aparece en recopilatorios: álbum y año dudosos")
        mine = propose_tags(t, best, self.overwrite, fields)

        def same_disc(c: Candidate) -> bool:   # otra edición del mismo disco y año: pista o género no importan
            return c.year == best.year and album_sim(c.album, best.album) >= SAME_ALBUM

        tied = [c for _, c in near[1:] if preference(c, live_ok) == preference(best, live_ok) and not same_disc(c)
                and propose_tags(t, c, self.overwrite, fields) != mine]
        msg = "el disco no coincide con tu etiqueta de álbum: solo título, artista y género" if track_only else ""
        if tied:
            # Decisión del usuario: en sus empates reales el primer resultado de iTunes era el disco original.
            # Se elige ese y el reporte lo anota para poder revisarlo.
            also = ", ".join(dict.fromkeys(c.album or "?" for c in tied[:3]))
            msg = "; ".join(x for x in (msg, f"empate entre discos: se eligió el primero de iTunes (también: {also})") if x)
        return MatchResult(t, "matched", best_score, best, others, msg, track_only)

    def _confirm_album(self, t: Track, q: Query, r: MatchResult,
                       ranked: list[tuple[float, Candidate]]) -> MatchResult:
        """iTunes sabe bien QUÉ canción es, pero a veces elige una reedición o un recopilatorio.
        MusicBrainz sabe cuál fue el disco ORIGINAL. Solo se consulta si el MP3 no trae álbum."""
        mb = next((p for p in self.providers if p.name == "musicbrainz"), None)
        if t.album or r.track_only or r.candidate.source == "musicbrainz" or mb is None:
            return r
        try:
            found = mb.search(q)
        except (OfflineError, HttpError):
            return r   # sin confirmación se queda lo de iTunes, que ya pasó todos los filtros
        live_ok = wants_live(t.title or t.norm_title)
        # Una grabación en vivo tiene su propia fecha: no sirve para confirmar la de estudio.
        sure = [c for c in found if score(q, c, self.separators) >= self.min_score and (live_ok or not is_live(c))]
        if not sure:
            return r

        def pref(c):
            return preference(c, live_ok)

        original = min(sure, key=pref)
        def independent(c: Candidate) -> bool:
            # Un recopilatorio o un sencillo suele ser su propia "grabación" con su propia fecha (Bravo Hits 2018,
            # el sencillo 'Drowning' 2002): no prueba nada, salvo que MusicBrainz conozca una publicación
            # claramente anterior a ese disco (El Cantante: 1978 en un recopilatorio de 1995).
            if not is_compilation(c) and not is_short_release(c):
                return True
            return (c.year or "").isdigit() and int(c.first_year) < int(c.year) - 1

        dated = [c for c in sure if (c.first_year or "").isdigit()]
        # Si hay evidencia, vale la fecha MÁS ANTIGUA conocida: 'Party Central' (2002) dice 2000, pero el sencillo
        # de Hotstepper es de 1994, así que 1994 es posible.
        first = min(int(c.first_year) for c in dated) if any(independent(c) for c in dated) else None

        def impossible(c: Candidate) -> bool:   # publicado antes de que existiera la grabación
            return bool(first and (c.year or "").isdigit() and int(c.year) < first - 1)

        def year(c: Candidate) -> int:
            return int(c.year) if (c.year or "").isdigit() else 9999

        # Solo se cambia lo que eligió iTunes si MusicBrainz conoce un disco MÁS ANTIGUO o si lo elegido es
        # sospechoso. Sin esto, una búsqueda de MusicBrainz que no trae el original (solo devuelve unas pocas
        # ediciones) cambiaba 'Más' (1997) por un disco en vivo de 2015.
        suspect = (is_live(r.candidate) and not live_ok) or is_reissue(r.candidate) or impossible(r.candidate)
        if not is_compilation(original) and not is_short_release(original) and (suspect or year(original) < year(r.candidate)):
            same = [(s, c) for s, c in ranked
                    if s >= self.min_score and c.source != "musicbrainz"
                    and album_sim(c.album, original.album) >= SAME_ALBUM]
            if same:   # iTunes también tiene el disco original: se usa (trae género y carátula buena)
                s, c = min(same, key=lambda x: (pref(x[1]), -x[0]))
                if c is r.candidate:
                    return r
                return MatchResult(t, "matched", s, c, [x for x in ranked if x[1] is not c][:3],
                                   f"disco confirmado con MusicBrainz: {original.album}")
            if album_sim(r.candidate.album, original.album) < SAME_ALBUM:
                # iTunes no tiene el original: se toma el de MusicBrainz, conservando el género de iTunes.
                c = replace(original, genre=original.genre or r.candidate.genre)
                return MatchResult(t, "matched", score(q, c, self.separators), c,
                                   [(r.score, r.candidate)] + r.alternatives[:2],
                                   f"iTunes proponía '{r.candidate.album}'; MusicBrainz indica el original")
        if not impossible(r.candidate):
            return r
        valid = [(s, c) for s, c in ranked
                 if s >= self.min_score and c.source != "musicbrainz" and not impossible(c)]
        if valid:
            s, c = min(valid, key=lambda x: (pref(x[1]), -x[0]))
            if not is_compilation(c):
                return MatchResult(t, "matched", s, c, [x for x in ranked if x[1] is not c][:3],
                                   f"descartado '{r.candidate.album}' ({r.candidate.year}): "
                                   f"la grabación es de {first} según MusicBrainz")
        return MatchResult(t, "review", r.score, r.candidate, r.alternatives,
                           f"iTunes dice {r.candidate.year}, pero la grabación es de {first} según MusicBrainz")

    def match(self, t: Track) -> MatchResult:
        choice = self.choices.get(choice_key(self.cfg, t.path)) if self.choices else None
        if choice is not None:   # lo decidió el usuario en la pantalla de revisión
            if choice.get("keep"):
                return MatchResult(t, "skipped", message="sin disco: lo decidiste tú")
            c = Candidate(**{k: v for k, v in choice.items() if k in CANDIDATE_FIELDS})
            return MatchResult(t, "matched", 1.0, c, [], "disco elegido por ti")
        q = query_for(t, self.unknown)
        if not q.title:
            return MatchResult(t, "no_query", message="sin título ni nombre de archivo útil")
        if not q.artist and not q.album_artist:
            return MatchResult(t, "no_match", message="sin artista: no se busca solo por título para no adivinar")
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
            if ranked and self._decide(t, ranked).status == "matched":
                break   # el primario ya dio un resultado seguro: no se molesta al secundario
        if not ranked:
            status = "offline" if offline else "error" if errors else "no_match"
            return MatchResult(t, status, message="; ".join(errors))
        r = self._decide(t, ranked)
        if r.status == "matched":
            r = self._confirm_album(t, q, r, ranked)
        if errors:
            r.message = "; ".join(errors + ([r.message] if r.message else []))
        return r

    def _artwork_for(self, result: MatchResult):
        """Carátula del mejor resultado; si falla, de otro resultado seguro del mismo álbum."""
        options = [result.candidate] + [c for s, c in result.alternatives
                                        if s >= self.min_score and album_sim(c.album, result.candidate.album) >= 0.99]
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
                changes = propose_tags(t, r.candidate, self.overwrite,
                                       TRACK_FIELDS if r.track_only else FIELDS)
                if changes:
                    plan.add(Action(ActionType.TAG, t.path, reason=reason, changes=changes))
                if wants_cover and r.track_only:
                    r.message += "; carátula: no se propone (el disco no coincide)"
                elif wants_cover:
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
