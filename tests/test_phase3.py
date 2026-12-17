import json
from pathlib import Path

import pytest
from fakes import TIMEOUT, FakeResponse, FakeSession, image_bytes, itunes_result, mb_recording
from mutagen.id3 import ID3

from simply_music.analyze import analyze
from simply_music.artwork import ArtworkError, ArtworkFetcher, prepare_image
from simply_music.cache import JsonCache
from simply_music.config import ConfigError, load_config
from simply_music.enrich import Enricher, propose_tags
from simply_music.http import HttpClient, HttpError, OfflineError
from simply_music.matching import score
from simply_music.models import ActionType, Plan, Track
from simply_music.providers import Candidate, ITunesProvider, MusicBrainzProvider, Query
from simply_music.tagger import ProtectedPathError, apply_tags, embed_cover, write_cover_jpg

SEPS = [" feat. ", " ft. ", " featuring ", " & ", ", ", " x "]


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(round(s, 2))
        self.t += s


def make_cfg(tmp_path, **over):
    base = {"network": {"contact": "genaro@test.dev"}, "cache": {"dir": tmp_path / "cache"}}
    for k, v in over.items():
        base.setdefault(k, {}).update(v) if isinstance(v, dict) else base.__setitem__(k, v)
    return load_config(input_dir=tmp_path / "in", output_dir=tmp_path / "out", **base)


def make_http(routes, offline=False, retries=2, clock=None):
    clock = clock or Clock()
    return HttpClient("Test/1 ( t@test.dev )", timeout_s=5, retries=retries, backoff_s=1,
                      rate_limits_s={"musicbrainz.org": 1.1}, offline=offline,
                      session=FakeSession(routes), sleep=clock.sleep, clock=clock)


def make_enricher(tmp_path, routes, offline=False, **cfg_over):
    cfg = make_cfg(tmp_path, **cfg_over)
    http = make_http(routes, offline=offline)
    cache = JsonCache(cfg["cache"]["dir"] / "metadata.json", 30 * 86400)
    return Enricher(cfg, http, cache, ArtworkFetcher.from_config(cfg, http)), http


def track(**kw):
    kw.setdefault("path", Path("in/x.mp3"))
    kw.setdefault("duration_s", 243.0)
    return Track(**kw)


TITI = itunes_result("Tití Me Preguntó", "Bad Bunny", "Un Verano Sin Ti", 243_700, track=5)
ITUNES_OK = {"itunes.apple.com": FakeResponse(body={"results": [TITI]}),
             "mzstatic.com": FakeResponse(body=image_bytes())}


# ---------- Configuración y bugs de fases anteriores ----------

def test_contact_is_required_to_go_online_but_not_offline(tmp_path):
    cfg = load_config(input_dir=tmp_path / "in", output_dir=tmp_path / "out")
    with pytest.raises(ConfigError):
        HttpClient.from_config(cfg)
    cfg["network"]["contact"] = "contacto@ejemplo.com"
    with pytest.raises(ConfigError):
        HttpClient.from_config(cfg)
    cfg["network"]["contact"] = "genaro@test.dev"
    assert "genaro@test.dev" in HttpClient.from_config(cfg).user_agent
    cfg["network"].update(contact="", offline=True)
    assert HttpClient.from_config(cfg).offline


def test_cache_dir_inside_input_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_config(input_dir=tmp_path / "in", output_dir=tmp_path / "out",
                    cache={"dir": tmp_path / "in" / ".cache"})


def test_numeric_id3v1_genre_is_translated(tmp_path, mp3):
    from mutagen.id3 import TCON

    from simply_music.scanner import read_track
    p = mp3(tmp_path / "g.mp3", title="x", artist="y")
    tags = ID3(p)
    tags.add(TCON(encoding=3, text=["(13)"]))
    tags.save(p)
    assert read_track(p).genre == "Pop"


# ---------- HTTP: reintentos, timeouts, ritmo ----------

def test_retries_timeouts_and_5xx_then_succeeds():
    clock = Clock()
    http = make_http({"api.test": [TIMEOUT, FakeResponse(503), FakeResponse(body={"ok": 1})]}, clock=clock)
    assert http.get_json("https://api.test/x") == {"ok": 1}
    assert clock.slept == [1, 2]                                  # backoff exponencial
    assert all(c["timeout"] == 5 for c in http.session.calls)     # siempre con timeout
    assert "t@test.dev" in http.session.calls[0]["headers"]["User-Agent"]


def test_gives_up_after_retries_on_timeout():
    http = make_http({"api.test": [TIMEOUT]}, retries=2)
    with pytest.raises(HttpError, match="Timeout"):
        http.get_json("https://api.test/x")
    assert len(http.session.calls) == 3


def test_404_is_not_retried_and_retry_after_is_honored():
    http = make_http({"api.test/missing": FakeResponse(404)})
    with pytest.raises(HttpError) as e:
        http.get_json("https://api.test/missing")
    assert e.value.status == 404 and len(http.session.calls) == 1

    clock = Clock()
    http = make_http({"api.test": [FakeResponse(429, headers={"Retry-After": "7"}),
                                   FakeResponse(body={})]}, clock=clock)
    http.get_json("https://api.test/x")
    assert clock.slept == [7]


def test_musicbrainz_rate_limit():
    clock = Clock()
    http = make_http({"musicbrainz.org": FakeResponse(body={})}, clock=clock)
    for _ in range(3):
        http.get_json("https://musicbrainz.org/ws/2/recording")
    assert clock.slept == [1.1, 1.1]


def test_invalid_json_and_oversized_download_fail_safely():
    http = make_http({"bad": FakeResponse(body=b"<html>"), "big": FakeResponse(body=b"x" * 100)})
    with pytest.raises(HttpError, match="JSON"):
        http.get_json("https://bad/x")
    with pytest.raises(HttpError, match="grande"):
        http.get_bytes("https://big/x", max_bytes=50)


def test_offline_client_never_touches_network():
    http = make_http({"": FakeResponse(body={})}, offline=True)
    with pytest.raises(OfflineError):
        http.get_json("https://itunes.apple.com/search")
    assert http.session.calls == []


# ---------- Caché ----------

def test_cache_expiry_empty_results_and_corrupt_file(tmp_path):
    now = [1000.0]
    c = JsonCache(tmp_path / "c.json", ttl_s=60, clock=lambda: now[0])
    c.set("vacío", [])
    c.save()
    c2 = JsonCache(tmp_path / "c.json", ttl_s=60, clock=lambda: now[0])
    assert c2.get("vacío") == (True, [])          # "sin resultados" también se recuerda
    assert c2.get("otra") == (False, None)
    now[0] += 61
    assert c2.get("vacío") == (False, None)
    assert c2.get("vacío", allow_expired=True) == (True, [])
    (tmp_path / "c.json").write_text("{roto")
    assert JsonCache(tmp_path / "c.json", 60).get("x") == (False, None)


def test_provider_uses_cache_on_second_search(tmp_path):
    http = make_http(ITUNES_OK)
    p = ITunesProvider(http, JsonCache(tmp_path / "c.json", 3600))
    q = Query("Tití Me Preguntó", "Bad Bunny")
    assert p.search(q)[0].album == "Un Verano Sin Ti"
    assert p.search(q)[0].album == "Un Verano Sin Ti"
    assert len(http.session.calls) == 1


# ---------- Proveedores ----------

def test_itunes_parsing():
    data = {"results": [TITI, {"wrapperType": "collection"}, {"wrapperType": "track", "kind": "music-video"}]}
    [c] = ITunesProvider.parse(data)
    assert (c.title, c.artist, c.album, c.year, c.track_no, c.genre) == \
        ("Tití Me Preguntó", "Bad Bunny", "Un Verano Sin Ti", "2022", 5, "Música Urbana")
    assert c.album_artist == "Bad Bunny" and c.duration_s == 243.7
    assert c.artwork_url.endswith("1000x1000bb.jpg")


def test_musicbrainz_parsing_collaborations_and_official_release_first():
    credit = [{"name": "Daddy Yankee", "joinphrase": " feat. "}, {"name": "Snow"}]
    rec = mb_recording("Con Calma", credit, 193_000, [
        {"id": "bootleg", "title": "Mix", "status": "Bootleg"},
        {"id": "0b9e7d3c-1111-4a8e-9c3e-000000000001", "title": "Con Calma", "status": "Official", "date": "2019-01-24",
         "artist-credit": [{"name": "Daddy Yankee"}],
         "media": [{"track": [{"number": "1"}]}]}])
    cands = MusicBrainzProvider.parse({"recordings": [rec]})
    c = cands[0]
    assert c.artist == "Daddy Yankee feat. Snow" and c.album == "Con Calma"
    assert (c.year, c.track_no, c.album_artist) == ("2019", 1, "Daddy Yankee")
    assert c.artwork_url == "https://coverartarchive.org/release/" + "0b9e7d3c-1111-4a8e-9c3e-000000000001" + "/front-1200"
    assert c.genre is None and cands[1].album == "Mix"


def test_musicbrainz_query_escapes_lucene_characters(tmp_path):
    http = make_http({"musicbrainz.org": FakeResponse(body={"recordings": []})})
    MusicBrainzProvider(http, JsonCache(tmp_path / "c.json", 60)).search(Query('Hola (Remix) "x"', "AC/DC"))
    q = http.session.calls[0]["params"]["query"]
    assert r'recording:"Hola \(Remix\) \"x\""' in q and r'artist:"AC\/DC"' in q


# ---------- Puntuación ----------

def test_score_good_match_ignores_accents_and_feat():
    q = Query("Titi Me Pregunto", "bad bunny feat. Alguien", duration_s=244)
    c = Candidate("itunes", "Tití Me Preguntó", "Bad Bunny", duration_s=243.7)
    assert score(q, c, SEPS) >= 0.95


@pytest.mark.parametrize("cand,cap", [
    (Candidate("itunes", "Otra Canción", "Bad Bunny", duration_s=243), 0.5),       # otro título
    (Candidate("itunes", "Tití Me Preguntó", "Karol G", duration_s=243), 0.5),     # otro artista
    (Candidate("itunes", "Tití Me Preguntó", "Bad Bunny", duration_s=300), 0.6),   # otra versión
])
def test_score_caps_wrong_matches(cand, cap):
    assert score(Query("Tití Me Preguntó", "Bad Bunny", duration_s=243), cand, SEPS) <= cap


def test_title_only_is_never_auto_accepted():
    c = Candidate("itunes", "Intro", "Cualquiera", duration_s=60)
    assert score(Query("Intro", None, duration_s=60), c, SEPS) <= 0.8


# ---------- Propuestas de etiquetas ----------

def test_only_missing_fields_are_proposed_and_accents_preserved():
    t = track(title="Titi me pregunto", artist="Bad Bunny")
    c = ITunesProvider.parse({"results": [TITI]})[0]
    ch = propose_tags(t, c, overwrite=set())
    assert "title" not in ch and "artist" not in ch                 # ya existían: no se tocan
    assert ch["album"] == [None, "Un Verano Sin Ti"] and ch["genre"] == [None, "Música Urbana"]
    assert propose_tags(t, c, {"title"})["title"] == ["Titi me pregunto", "Tití Me Preguntó"]


def test_enrich_proposes_tag_and_cover_actions_without_touching_files(tmp_path, mp3):
    f = mp3(tmp_path / "in/titi.mp3", seconds=243, title="Tití Me Preguntó", artist="Bad Bunny")
    before = f.read_bytes()
    from simply_music.scanner import read_track
    t = read_track(f)
    e, http = make_enricher(tmp_path, ITUNES_OK)
    plan = Plan()
    [r] = e.enrich([t], plan)
    assert r.status == "matched" and r.score >= 0.85
    tag, cover = plan.actions
    assert tag.type == ActionType.TAG and tag.changes["album"] == [None, "Un Verano Sin Ti"]
    assert cover.type == ActionType.COVER and cover.changes["width"] == 1000
    assert Path(cover.changes["image"]).is_relative_to(tmp_path / "cache")
    assert f.read_bytes() == before                                   # el original no cambió
    mb = [c for c in http.session.calls if "musicbrainz" in c["url"]]
    assert len(mb) == 1 and r.candidate.source == "itunes"   # solo para confirmar el disco; si falla, vale iTunes


def test_falls_back_to_musicbrainz_when_itunes_has_nothing(tmp_path):
    rec = mb_recording("Pedro Navaja", [{"name": "Rubén Blades"}], 440_000, [
        {"id": "0b9e7d3c-9999-4a8e-9c3e-000000000009", "title": "Siembra", "status": "Official", "date": "1978",
         "media": [{"track": [{"number": "4"}]}]}])
    routes = {"itunes.apple.com": FakeResponse(body={"results": []}),
              "musicbrainz.org": FakeResponse(body={"recordings": [rec]}),
              "coverartarchive.org": FakeResponse(body=image_bytes(1200, 1200, "PNG"))}
    e, http = make_enricher(tmp_path, routes)
    plan = Plan()
    [r] = e.enrich([track(title="Pedro Navaja", artist="Ruben Blades", duration_s=439)], plan)
    assert r.status == "matched" and r.candidate.source == "musicbrainz"
    assert plan.actions[0].changes["album"] == [None, "Siembra"]
    assert plan.actions[1].changes["width"] == 1000                    # PNG 1200 -> JPEG 1000


def test_low_confidence_goes_to_review_and_is_not_applied(tmp_path):
    wrong = itunes_result("Tití Me Preguntó (En Vivo)", "Bad Bunny", "Live", 300_000)
    e, _ = make_enricher(tmp_path, {"itunes.apple.com": FakeResponse(body={"results": [wrong]}),
                                    "musicbrainz.org": FakeResponse(body={"recordings": []})})
    plan = Plan()
    [r] = e.enrich([track(title="Tití Me Preguntó", artist="Bad Bunny")], plan)
    assert r.status == "review" and plan.actions == []


def test_incorrect_results_are_rejected(tmp_path):
    other = itunes_result("Despacito", "Luis Fonsi", "Vida", 229_000)
    e, _ = make_enricher(tmp_path, {"itunes.apple.com": FakeResponse(body={"results": [other]}),
                                    "musicbrainz.org": FakeResponse(body={"recordings": []})})
    plan = Plan()
    [r] = e.enrich([track(title="Gasolina", artist="Daddy Yankee", duration_s=192)], plan)
    assert r.status == "no_match" and plan.actions == []


def test_tied_results_with_different_albums_take_the_first_and_say_so(tmp_path):
    a = itunes_result("Tití Me Preguntó", "Bad Bunny", "Un Verano Sin Ti", 243_700, year="2022")
    b = itunes_result("Tití Me Preguntó", "Bad Bunny", "Otro Disco", 243_700, year="2022")
    e, _ = make_enricher(tmp_path, {"itunes.apple.com": FakeResponse(body={"results": [a, b]}),
                                    "musicbrainz.org": FakeResponse(body={"recordings": []})})
    plan = Plan()
    [r] = e.enrich([track(title="Tití Me Preguntó", artist="Bad Bunny")], plan)
    assert r.status == "matched" and r.candidate.album == "Un Verano Sin Ti" and "Otro Disco" in r.message
    assert r.alternatives and r.alternatives[0][1].album == "Otro Disco"


def test_existing_artwork_is_preserved(tmp_path):
    e, http = make_enricher(tmp_path, ITUNES_OK)
    plan = Plan()
    e.enrich([track(title="Tití Me Preguntó", artist="Bad Bunny", has_cover=True)], plan)
    assert [a.type for a in plan.actions] == [ActionType.TAG]
    assert not any("mzstatic" in c["url"] for c in http.session.calls)


def test_invalid_artwork_does_not_block_tags(tmp_path):
    routes = {**ITUNES_OK, "mzstatic.com": FakeResponse(body=b"<html>no soy imagen</html>")}
    e, _ = make_enricher(tmp_path, routes)
    plan = Plan()
    [r] = e.enrich([track(title="Tití Me Preguntó", artist="Bad Bunny")], plan)
    assert [a.type for a in plan.actions] == [ActionType.TAG] and "carátula" in r.message


def test_api_failure_is_reported_not_raised(tmp_path):
    e, _ = make_enricher(tmp_path, {"itunes.apple.com": [TIMEOUT], "musicbrainz.org": FakeResponse(503)})
    plan = Plan()
    [r] = e.enrich([track(title="Tití Me Preguntó", artist="Bad Bunny")], plan)
    assert r.status == "error" and "itunes" in r.message and "musicbrainz" in r.message


def test_offline_uses_cache_then_reports_offline(tmp_path):
    e, _ = make_enricher(tmp_path, ITUNES_OK)
    e.enrich([track(title="Tití Me Preguntó", artist="Bad Bunny")], Plan())   # llena la caché

    off, http = make_enricher(tmp_path, {}, offline=True)
    plan = Plan()
    r1, r2 = off.enrich([track(title="Tití Me Preguntó", artist="Bad Bunny"),
                         track(title="Canción Nueva", artist="Nadie")], plan)
    assert r1.status == "matched" and {a.type for a in plan.actions} == {ActionType.TAG, ActionType.COVER}
    assert r2.status == "offline" and http.session.calls == []


def test_complete_tracks_and_duplicates_are_skipped(tmp_path):
    full = dict(title="a", artist="b", album="c", album_artist="b", year="2000", track_no=1, genre="Salsa")
    e, http = make_enricher(tmp_path, ITUNES_OK)
    dup = track(title="x", artist="y", path=Path("in/dup.mp3"))
    res = e.enrich([track(has_cover=True, **full), dup], Plan(), skip={Path("in/dup.mp3")})
    assert [r.status for r in res] == ["skipped", "skipped"] and http.session.calls == []


# ---------- Carátulas ----------

@pytest.mark.parametrize("raw,msg", [
    (b"", "vacía"),
    (b"GIF89a....", "válida"),
    (image_bytes(1200, 1200, "GIF", "P"), "formato"),
    (image_bytes(100, 100), "pequeña"),
    (image_bytes(1200, 600), "cuadrada"),
])
def test_invalid_images_are_rejected(raw, msg):
    with pytest.raises(ArtworkError, match=msg):
        prepare_image(raw, 1000, 300)


def test_images_are_resized_and_converted_to_jpeg():
    import io

    from PIL import Image
    data, w, h = prepare_image(image_bytes(1500, 1500, "PNG", "RGBA"), 1000, 300)
    im = Image.open(io.BytesIO(data))
    assert (im.format, im.mode, w, h) == ("JPEG", "RGB", 1000, 1000)
    small = image_bytes(600, 600)
    assert prepare_image(small, 1000, 300)[0] == small                 # JPEG válido: no se recomprime


def test_artwork_download_is_cached_on_disk(tmp_path):
    http = make_http({"img.test": FakeResponse(body=image_bytes())})
    f = ArtworkFetcher(http, tmp_path)
    a1 = f.get("https://img.test/a.jpg")
    a2 = f.get("https://img.test/a.jpg")
    assert a1.path == a2.path and a1.path.exists() and len(http.session.calls) == 1


# ---------- Escritura de etiquetas (para la Fase 4, sobre copias) ----------

def test_tagger_refuses_input_dir_and_keeps_existing_cover(tmp_path, mp3):
    original = mp3(tmp_path / "in/a.mp3", title="a", artist="b")
    with pytest.raises(ProtectedPathError):
        apply_tags(original, {"album": [None, "X"]}, protected=[tmp_path / "in"])
    with pytest.raises(ProtectedPathError):
        embed_cover(original, b"jpg", protected=[tmp_path / "in"])

    copy = mp3(tmp_path / "out/a.mp3", title="a", artist="b", cover=True)
    apply_tags(copy, {"album": [None, "Un Verano Sin Ti"], "genre": [None, "Música Urbana"]},
               protected=[tmp_path / "in"])
    jpeg = image_bytes(500, 500)
    assert embed_cover(copy, jpeg, [tmp_path / "in"]) is False         # ya tenía: se respeta
    assert embed_cover(copy, jpeg, [tmp_path / "in"], replace=True) is True
    tags = ID3(copy)
    assert str(tags["TALB"]) == "Un Verano Sin Ti" and str(tags["TCON"]) == "Música Urbana"
    assert tags.getall("APIC")[0].data == jpeg
    assert write_cover_jpg(tmp_path / "out", jpeg, [tmp_path / "in"]) is True
    assert write_cover_jpg(tmp_path / "out", b"otro", [tmp_path / "in"]) is False


# ---------- Vista previa completa ----------

def test_analyze_end_to_end_is_read_only(tmp_path, mp3):
    mp3(tmp_path / "in/Bad Bunny - Tití Me Preguntó.mp3", seconds=243, kbps=320)   # sin etiquetas
    mp3(tmp_path / "in/copia.mp3", seconds=243, kbps=320)                          # duplicado exacto
    snapshot = {p: p.read_bytes() for p in (tmp_path / "in").iterdir()}
    e, _ = make_enricher(tmp_path, ITUNES_OK)
    tracks, errors, groups, plan, results = analyze(e.cfg, enricher=e)
    assert len(groups) == 1 and errors == []
    assert sorted(r.status for r in results) == ["matched", "skipped"]
    assert plan.summary() == {"tag": 1, "cover": 1}
    tag = next(a for a in plan.actions if a.type == ActionType.TAG)
    assert tag.changes["artist"] == [None, "Bad Bunny"] and tag.changes["title"] == [None, "Tití Me Preguntó"]
    assert {p: p.read_bytes() for p in (tmp_path / "in").iterdir()} == snapshot
    json.dumps([a.to_log() for a in plan.actions])                     # serializable para el log
