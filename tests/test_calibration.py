"""Calibración con los resultados reales de la primera prueba en Termux (16-dic-2026)."""
from pathlib import Path

import pytest
from fakes import FakeResponse, image_bytes, itunes_result
from test_phase3 import make_enricher

from simply_music.matching import album_core, is_compilation, preference
from simply_music.models import Plan, Track
from simply_music.providers import Candidate, MusicBrainzProvider

MB_EMPTY = {"musicbrainz.org": FakeResponse(body={"recordings": []})}


def run(tmp_path, results, **track_kw):
    routes = {"itunes.apple.com": FakeResponse(body={"results": results}),
              "mzstatic.com": FakeResponse(body=image_bytes()), **MB_EMPTY}
    e, http = make_enricher(tmp_path, routes)
    plan = Plan()
    track_kw.setdefault("path", Path("in/x.mp3"))
    [r] = e.enrich([Track(**track_kw)], plan)
    return r, plan, http


@pytest.mark.parametrize("album,core", [
    ("Barrio Fino (Deluxe Version)", "Barrio Fino"),
    ("SEX and LOVE (Bonus Track Edition)", "SEX and LOVE"),
    ("Más (Bonus Version)", "Más"),
    ("Meet The Orphans (Deluxe Edition)", "Meet The Orphans"),
    ("Tití Me Preguntó - Single", "Tití Me Preguntó"),
    ("3.0", "3.0"),
])
def test_album_core(album, core):
    assert album_core(album) == core


def test_compilation_detection():
    assert is_compilation(Candidate("i", "x", album="Jerry Masucci Presents: Super Salsa Singers, Vol. 3"))
    assert is_compilation(Candidate("i", "x", album="Grandes Éxitos"))
    assert is_compilation(Candidate("i", "x", album="Cualquiera", compilation=True))
    assert not is_compilation(Candidate("i", "x", album="Siembra"))
    assert not is_compilation(Candidate("i", "x", album="Un Verano Sin Ti"))


def test_preference_order():
    studio = Candidate("i", "x", album="Barrio Fino", year="2004")
    deluxe = Candidate("i", "x", album="Barrio Fino (Deluxe Version)", year="2004")
    single = Candidate("i", "x", album="Gasolina - Single", year="2004")
    comp = Candidate("i", "x", album="Reggaeton Hits", year="2003")
    assert sorted([comp, single, deluxe, studio], key=preference) == [studio, deluxe, single, comp]


# --- Casos reales ---

def test_edition_tie_picks_standard_edition(tmp_path):
    """Gasolina / Corazón Partío / Danza Kuduro salieron en revisión por empate normal vs Deluxe."""
    r, plan, _ = run(tmp_path, [
        itunes_result("Gasolina", "Daddy Yankee", "Barrio Fino (Deluxe Version)", 192_000, year="2004", track=8),
        itunes_result("Gasolina", "Daddy Yankee", "Barrio Fino", 192_000, year="2004", track=5),
    ], title="Gasolina", artist="Daddy Yankee", duration_s=192)
    assert r.status == "matched" and r.candidate.album == "Barrio Fino"
    tag = plan.actions[0]
    assert tag.changes["album"] == [None, "Barrio Fino"] and tag.changes["track_no"] == [None, 5]


def test_only_deluxe_available_is_still_matched(tmp_path):
    r, _, _ = run(tmp_path, [itunes_result("Bailando", "Enrique Iglesias", "SEX and LOVE (Bonus Track Edition)",
                                           243_000, year="2014")],
                  title="Bailando", artist="Enrique Iglesias", duration_s=243)
    assert r.status == "matched"


def test_existing_album_tag_rejects_compilation_data(tmp_path):
    """Pedro Navaja con álbum 'Siembra' recibía año y pista de un recopilatorio."""
    r, plan, http = run(tmp_path, [
        itunes_result("Pedro Navaja", "Ruben Blades",
                      "Jerry Masucci Presents: Super Salsa Singers, Vol. 3", 441_000, year="1980", track=2, genre="Salsa"),
    ], title="Pedro Navaja", artist="Ruben Blades", album="Siembra", duration_s=441)
    assert r.status == "matched" and r.track_only
    [tag] = plan.actions                                        # sin carátula del recopilatorio
    assert tag.changes == {"genre": [None, "Salsa"]}           # ni año ni pista ni artista del álbum
    assert not any("mzstatic" in c["url"] for c in http.session.calls)


def test_existing_album_tag_picks_matching_release(tmp_path):
    r, plan, _ = run(tmp_path, [
        itunes_result("Pedro Navaja", "Rubén Blades", "Lo Mejor de Rubén Blades", 441_000, year="1990", track=1),
        itunes_result("Pedro Navaja", "Willie Colón & Rubén Blades", "Siembra", 441_000, year="1978", track=4),
    ], title="Pedro Navaja", artist="Rubén Blades", album="Siembra", duration_s=441)
    assert r.status == "matched" and not r.track_only and r.candidate.album == "Siembra"
    assert plan.actions[0].changes["year"] == [None, "1978"]


def test_compilation_without_album_tag_goes_to_review(tmp_path):
    """El Cantante: el resultado era un recopilatorio con año falso."""
    r, plan, _ = run(tmp_path, [
        itunes_result("El Cantante", "Héctor Lavoe", "Grandes Éxitos de la Salsa", 622_000, year="1995",
                      collection_artist="Various Artists"),
    ], title=None, artist=None, norm_title="El Cantante", norm_artist="Héctor Lavoe", duration_s=622)
    assert r.status == "review" and "recopilatorios" in r.message and plan.actions == []


def test_studio_album_beats_compilation_in_a_tie(tmp_path):
    r, _, _ = run(tmp_path, [
        itunes_result("El Cantante", "Héctor Lavoe", "Éxitos Salseros", 622_000, year="1990"),
        itunes_result("El Cantante", "Héctor Lavoe", "Comedia", 622_000, year="1978"),
    ], title="El Cantante", artist="Héctor Lavoe", duration_s=622)
    assert r.status == "matched" and r.candidate.album == "Comedia"


def test_no_artist_means_no_search(tmp_path):
    """audio_0042.mp3 encontró 'Audio 002' de otro artista buscando solo por título."""
    r, plan, http = run(tmp_path, [itunes_result("Audio 002", "Next To Blue", "Audio 002 - Single", 180_000)],
                        title=None, artist=None, norm_title="audio_0042", norm_artist="Artista Desconocido",
                        duration_s=180)
    assert r.status == "no_match" and "sin artista" in r.message
    assert http.session.calls == [] and plan.actions == []


def test_musicbrainz_marks_compilations():
    rec = {"id": "r", "title": "x", "length": 1000, "artist-credit": [{"name": "A"}], "releases": [
        {"id": "0b9e7d3c-1111-4a8e-9c3e-000000000001", "title": "Hits",
         "release-group": {"secondary-types": ["Compilation"]}},
        {"id": "0b9e7d3c-1111-4a8e-9c3e-000000000002", "title": "Disco",
         "artist-credit": [{"name": "Various Artists"}]},
        {"id": "0b9e7d3c-1111-4a8e-9c3e-000000000003", "title": "Estudio", "status": "Official"}]}
    by = {c.album: c.compilation for c in MusicBrainzProvider.parse({"recordings": [rec]})}
    assert by == {"Estudio": False, "Hits": True, "Disco": True}


def test_review_lists_alternatives_in_preview(tmp_path, capsys, mp3):
    from simply_music import analyze as an
    a = itunes_result("Tití Me Preguntó", "Bad Bunny", "Un Verano Sin Ti", 243_700, year="2022",
                      collection_artist="Various Artists")             # solo recopilatorios: sigue a revisión
    b = itunes_result("Tití Me Preguntó", "Bad Bunny", "Otro Disco", 243_700, year="2022",
                      collection_artist="Various Artists")
    mp3(tmp_path / "in/Bad Bunny - Tití Me Preguntó.mp3", seconds=243)
    e, _ = make_enricher(tmp_path, {"itunes.apple.com": FakeResponse(body={"results": [a, b]}), **MB_EMPTY})
    _, _, _, _, results = an.analyze(e.cfg, enricher=e)
    assert results[0].status == "review"
    assert results[0].alternatives[0][1].album in {"Otro Disco", "Un Verano Sin Ti"}


# --- Segunda prueba real: reediciones y años imposibles ---

MBID = "0b9e7d3c-{}-4a8e-9c3e-00000000000{}"


def mb_rel(n, title, kind="Album", secondary=(), count=None, date=None, status="Official"):
    rel = {"id": MBID.format(str(n) * 4, n), "title": title, "status": status,
           "release-group": {"primary-type": kind, "secondary-types": list(secondary)}}
    if count:
        rel["track-count"] = count
    if date:
        rel["date"] = date
    return rel


def mb_body(title, artist, ms, first, releases):
    return {"recordings": [{"id": "rec", "title": title, "length": ms, "first-release-date": first,
                            "artist-credit": [{"name": artist}], "releases": releases}]}


def run_both(tmp_path, itunes, mb, **track_kw):
    routes = {"itunes.apple.com": FakeResponse(body={"results": itunes}),
              "musicbrainz.org": FakeResponse(body=mb),
              "mzstatic.com": FakeResponse(body=image_bytes()),
              "coverartarchive.org": FakeResponse(body=image_bytes())}
    e, http = make_enricher(tmp_path, routes)
    plan = Plan()
    track_kw.setdefault("path", Path("in/x.mp3"))
    [r] = e.enrich([Track(**track_kw)], plan)
    return r, plan


def test_reissue_and_single_lose_to_full_album():
    from simply_music.matching import is_reissue, is_short_release
    reissue = Candidate("i", "Gasolina", album="VERANO GASOLINA 2024", year="2004", track_count=4)
    album = Candidate("i", "Gasolina", album="Barrio Fino", year="2004", track_count=21)
    assert is_reissue(reissue) and is_short_release(reissue)
    assert not is_reissue(album) and not is_short_release(album)
    assert min([reissue, album], key=preference) is album
    assert not is_reissue(Candidate("i", "x", album="1989", year="1989"))   # un disco llamado como su año


def test_gasolina_reissue_is_replaced_by_original_album(tmp_path):
    itunes = [itunes_result("Gasolina", "Daddy Yankee", "VERANO GASOLINA 2024", 192_000, year="2004", track=1),
              itunes_result("Gasolina", "Daddy Yankee", "Barrio Fino (Bonus Track Version)", 192_000,
                            year="2004", track=5)]
    itunes[0]["trackCount"], itunes[1]["trackCount"] = 4, 22
    mb = mb_body("Gasolina", "Daddy Yankee", 192_000, "2004-07-13", [
        mb_rel(1, "Gasolina", kind="Single", count=2, date="2004-07-13"),
        mb_rel(2, "Barrio Fino", count=21, date="2004-07-13")])
    r, plan = run_both(tmp_path, itunes, mb, title=None, artist=None, norm_title="Gasolina",
                       norm_artist="Daddy Yankee", duration_s=192)
    assert r.status == "matched" and r.candidate.source == "itunes"
    assert r.candidate.album == "Barrio Fino (Bonus Track Version)"
    assert plan.actions[0].changes["track_no"] == [None, 5]


def test_musicbrainz_original_used_when_itunes_lacks_it(tmp_path):
    """El Cantante: iTunes solo tiene un disco con año 1969; la grabación es de 1978 ('Comedia')."""
    itunes = [itunes_result("El Cantante", "Héctor Lavoe", "El Cantante de los Cantantes", 622_000,
                            year="1969", track=2, genre="Música tropical")]
    mb = mb_body("El Cantante", "Héctor Lavoe", 622_000, "1978", [
        mb_rel(1, "Comedia", count=6, date="1978"),
        mb_rel(2, "Lo Mejor de Héctor Lavoe", secondary=["Compilation"], count=14, date="1995")])
    r, plan = run_both(tmp_path, itunes, mb, title="El Cantante", artist="Héctor Lavoe", duration_s=622)
    assert r.status == "matched" and r.candidate.source == "musicbrainz"
    assert "MusicBrainz" in r.message
    ch = plan.actions[0].changes
    assert ch["album"] == [None, "Comedia"] and ch["year"] == [None, "1978"]
    assert ch["genre"] == [None, "Música tropical"]                     # el género se conserva de iTunes
    assert "coverartarchive" in plan.actions[1].changes["source_url"]


def test_impossible_year_goes_to_review_when_original_unknown(tmp_path):
    itunes = [itunes_result("El Cantante", "Héctor Lavoe", "El Cantante de los Cantantes", 622_000, year="1969")]
    mb = mb_body("El Cantante", "Héctor Lavoe", 622_000, "1978", [
        mb_rel(1, "Salsa Hits", secondary=["Compilation"], date="1995")])
    r, plan = run_both(tmp_path, itunes, mb, title="El Cantante", artist="Héctor Lavoe", duration_s=622)
    assert r.status == "review" and "1978" in r.message and plan.actions == []


def test_itunes_kept_when_musicbrainz_agrees(tmp_path):
    itunes = [itunes_result("Despacito", "Luis Fonsi", "VIDA", 229_000, year="2017", track=9)]
    itunes[0]["trackCount"] = 14
    mb = mb_body("Despacito", "Luis Fonsi", 229_000, "2017", [mb_rel(1, "Vida", count=14, date="2019")])
    r, plan = run_both(tmp_path, itunes, mb, title="Despacito", artist="Luis Fonsi", duration_s=229)
    assert r.status == "matched" and r.candidate.source == "itunes" and r.candidate.album == "VIDA"


def test_musicbrainz_down_keeps_itunes_result(tmp_path):
    routes = {"itunes.apple.com": FakeResponse(body={"results": [
                  itunes_result("Despacito", "Luis Fonsi", "VIDA", 229_000, year="2017")]}),
              "musicbrainz.org": FakeResponse(503), "mzstatic.com": FakeResponse(body=image_bytes())}
    e, _ = make_enricher(tmp_path, routes)
    [r] = e.enrich([Track(Path("in/x.mp3"), title="Despacito", artist="Luis Fonsi", duration_s=229)], Plan())
    assert r.status == "matched" and r.candidate.album == "VIDA"


def test_musicbrainz_parses_release_kind_counts_and_first_year():
    [c] = MusicBrainzProvider.parse(mb_body("x", "A", 1000, "1978-05-01", [mb_rel(1, "Disco", kind="EP", count=4)]))
    assert (c.release_kind, c.track_count, c.first_year) == ("ep", 4, "1978")


def test_impossible_year_discarded_and_studio_album_chosen(tmp_path):
    """Tercera prueba real: iTunes también traía 'Comedia' (1978) y 'Greatest Hits' (1978)."""
    itunes = [itunes_result("El Cantante", "Héctor Lavoe", "El Cantante de los Cantantes", 622_000, year="1969"),
              itunes_result("El Cantante", "Héctor Lavoe", "Greatest Hits", 632_000, year="1978"),
              itunes_result("El Cantante", "Héctor Lavoe", "Comedia", 632_000, year="1978", track=3)]
    mb = mb_body("El Cantante", "Héctor Lavoe", 622_000, "1978", [
        mb_rel(1, "Salsa Hits", secondary=["Compilation"], date="1995")])
    r, plan = run_both(tmp_path, itunes, mb, title="El Cantante", artist="Héctor Lavoe", duration_s=622)
    assert r.status == "matched" and r.candidate.album == "Comedia" and "1969" in r.message
    assert plan.actions[0].changes["year"] == [None, "1978"]


def test_impossible_year_with_only_compilations_left_goes_to_review(tmp_path):
    itunes = [itunes_result("El Cantante", "Héctor Lavoe", "El Cantante de los Cantantes", 622_000, year="1969"),
              itunes_result("El Cantante", "Héctor Lavoe", "Greatest Hits", 622_000, year="1978")]
    mb = mb_body("El Cantante", "Héctor Lavoe", 622_000, "1978", [
        mb_rel(1, "Salsa Hits", secondary=["Compilation"], date="1995")])
    r, plan = run_both(tmp_path, itunes, mb, title="El Cantante", artist="Héctor Lavoe", duration_s=622)
    assert r.status == "review" and plan.actions == []


# --- Cuarta prueba real: disco en vivo elegido como original ---

def test_live_album_is_not_taken_as_original(tmp_path):
    """Corazón Partío iba a 'El tren de los momentos: En vivo desde Buenos Aires' en vez de 'Más'."""
    itunes = [itunes_result("Corazón Partío", "Alejandro Sanz", "Más (Bonus Version)", 345_000, year="1997", track=3),
              itunes_result("Corazón Partío", "Alejandro Sanz", "El tren de los momentos: En vivo desde Buenos Aires",
                            345_000, year="2007", track=8)]
    mb = mb_body("Corazón Partío", "Alejandro Sanz", 345_000, "2007", [
        mb_rel(1, "El tren de los momentos: En vivo desde Buenos Aires", secondary=["Live"], count=20, date="2007")])
    r, plan = run_both(tmp_path, itunes, mb, title="Corazon Partio", artist="Alejandro Sanz", duration_s=345)
    assert r.status == "matched" and r.candidate.album == "Más (Bonus Version)"
    assert plan.actions[0].changes["year"] == [None, "1997"]


def test_live_version_track_prefers_live_album(tmp_path):
    itunes = [itunes_result("Corazón Partío (En Vivo)", "Alejandro Sanz", "Más", 345_000, year="1997"),
              itunes_result("Corazón Partío (En Vivo)", "Alejandro Sanz", "El tren de los momentos: En vivo",
                            345_000, year="2007")]
    r, _ = run_both(tmp_path, itunes, {"recordings": []}, title="Corazón Partío (En Vivo)",
                    artist="Alejandro Sanz", duration_s=345)
    assert r.status == "matched" and "En vivo" in r.candidate.album


def test_live_detection():
    from simply_music.matching import is_live, wants_live
    assert is_live(Candidate("i", "x", album="MTV Unplugged"))
    assert is_live(Candidate("i", "x", album="Disco", live=True))
    assert not is_live(Candidate("i", "x", album="Vivir"))          # "Vivir" no es "en vivo"
    assert not is_live(Candidate("i", "Vivir Mi Vida", album="3.0"))
    assert is_live(Candidate("i", "x", album="Sirope Vivo"))                 # quinta prueba real
    assert not is_live(Candidate("i", "Vivo Por Ella", album="Romanza"))     # la palabra en el título no basta
    assert not is_live(Candidate("i", "Live and Let Die", album="Wings"))
    assert wants_live("Tití Me Preguntó (En Vivo)") and wants_live("Song - Live")
    assert not wants_live("Tití Me Preguntó") and not wants_live("Vivo Por Ella")


def test_musicbrainz_never_swaps_to_a_newer_album(tmp_path):
    """Quinta prueba real: MusicBrainz solo trajo 'Sirope Vivo' (2015, sin marca Live) y se cambió 'Más' (1997)."""
    itunes = [itunes_result("Corazón Partío", "Alejandro Sanz", "Más (Bonus Version)", 345_000, year="1997", track=3),
              itunes_result("Corazón Partío", "Alejandro Sanz", "Sirope Vivo", 345_000, year="2015", track=12)]
    mb = mb_body("Corazón Partío", "Alejandro Sanz", 345_000, "1997", [
        mb_rel(1, "Grandes Momentos", count=14, date="2015", status="Official")])
    r, plan = run_both(tmp_path, itunes, mb, title="Corazon Partio", artist="Alejandro Sanz", duration_s=345)
    assert r.status == "matched" and r.candidate.album == "Más (Bonus Version)"
    assert plan.actions[0].changes["year"] == [None, "1997"]


# ---------- Calibración con la música real del usuario (M4A sin etiquetas, 17-dic-2026) ----------

def _routes(itunes):
    return {"itunes.apple.com": FakeResponse(body={"results": itunes}),
            "musicbrainz.org": FakeResponse(body={"recordings": []}),
            "mzstatic.com": FakeResponse(body=image_bytes())}


def _match(tmp_path, itunes, title, artist, secs):
    e, _ = make_enricher(tmp_path, _routes(itunes))
    plan = Plan()
    [r] = e.enrich([Track(Path("in/x.m4a"), norm_title=title, norm_artist=artist, duration_s=secs)], plan)
    return r, plan


def _it(album, year, track, count, genre="Rock", title="Song", artist="Band", ms=200_000, various=False):
    r = itunes_result(title, artist, album, ms, year=year, track=track, genre=genre,
                      collection_artist="Various Artists" if various else None)
    r["trackCount"] = count
    return r


def test_same_album_in_two_editions_is_not_a_tie(tmp_path):
    """No Rain: dos ediciones del mismo disco y año (13 y 18 pistas), solo cambia el género."""
    r, plan = _match(tmp_path, [_it("Blind Melon", "1992", 7, 13, "Adult Alternative"),
                                _it("Throwback Tunes: 90s", "1992", 1, 20, various=True),
                                _it("Blind Melon", "1992", 7, 18)], "Song", "Band", 200)
    assert r.status == "matched" and r.candidate.album == "Blind Melon" and r.candidate.genre == "Adult Alternative"
    assert plan.actions[0].changes["track_no"] == [None, 7]


def test_album_name_casing_and_edition_track_numbers_are_not_a_tie(tmp_path):
    """Mr. Jones ('August and' / 'August And') y Coolio (pista 3/17 y 2/14 del mismo disco)."""
    r, _ = _match(tmp_path, [_it("August and Everything After", "1993", 3, 11),
                             _it("Films About Ghosts: The Best Of...", "1993", 7, 17),
                             _it("August And Everything After", "1993", 3, 17),
                             _it("Counting Crows: The Collection", "1993", 3, 11)], "Song", "Band", 200)
    assert r.status == "matched" and r.candidate.album == "August and Everything After"
    r, _ = _match(tmp_path / "b", [_it("Gangsta's Paradise", "1995", 3, 17),
                                   _it("Gangsta's Paradise", "1995", 2, 14),
                                   _it("Greatest Hits", "1995", 1, 10)], "Song", "Band", 200)
    assert r.status == "matched" and r.candidate.track_no == 3


def test_superhits_and_multi_album_bundles_are_compilations(tmp_path):
    assert is_compilation(Candidate("i", "x", album="International Superhits!"))
    assert is_compilation(Candidate("i", "x", album="Enema of the State / Take Off Your Pants and Jacket / Blink-182"))
    assert not is_compilation(Candidate("i", "x", album="AC/DC Live"))           # '/' sin espacios no es un paquete
    r, _ = _match(tmp_path, [_it("Dookie", "1994", 7, 15), _it("Dookie", "1994", 7, 0),
                             _it("International Superhits!", "1994", 5, 21)], "Song", "Band", 200)
    assert r.status == "matched" and r.candidate.album == "Dookie"


def test_tie_between_different_albums_takes_itunes_first_and_says_so(tmp_path):
    """Decisión del usuario (17-dic-2026): en sus 9 empates reales ('Nevermind' vs 'Nirvana', '14:59' vs
    'Summer of Sugar Ray'...) el primer resultado de iTunes era el disco original."""
    r, plan = _match(tmp_path, [_it("Disco Uno", "1999", 3, 12), _it("Disco Dos", "1999", 5, 12)], "Song", "Band", 200)
    assert r.status == "matched" and r.candidate.album == "Disco Uno"
    assert "empate" in r.message and "Disco Dos" in r.message
    assert plan.actions[0].changes["track_no"] == [None, 3]


def _mb_compilations(title, artist, ms, items):
    """Cada recopilatorio con su propia grabación y 'primera publicación' = su propio año (así lo devolvió MusicBrainz)."""
    return {"recordings": [{"id": f"rec{i}", "title": title, "length": ms, "first-release-date": first,
                            "artist-credit": [{"name": artist}],
                            "releases": [mb_rel(i, album, secondary=["Compilation"], date=date)]}
                           for i, (album, date, first) in enumerate(items, 1)]}


def test_compilation_only_musicbrainz_does_not_make_itunes_year_impossible(tmp_path):
    """Killing Me Softly: MusicBrainz solo trajo recopilatorios de 2012-2020; 'The Score' (1996) es correcto."""
    itunes = [itunes_result("Killing Me Softly With His Song", "Fugees", "The Score", 298_000, year="1996", track=8)]
    mb = _mb_compilations("Killing Me Softly With His Song", "Fugees", 299_000, [
        ("Bravo Hits 90's", "2018", "2018"), ("The Classic R&B Collection", "2017", "2017"),
        ("Ministry of Sound: 90s Baby", "2018", "2017")])
    r, plan = run_both(tmp_path, itunes, mb, norm_title="Killing Me Softly With His Song", norm_artist="Fugees",
                       duration_s=298)
    assert r.status == "matched" and r.candidate.album == "The Score"
    assert plan.actions[0].changes["year"] == [None, "1996"]


def test_compilation_dated_after_its_recording_still_proves_the_year(tmp_path):
    """Si MusicBrainz sabe que la grabación es anterior al recopilatorio (1978 vs 1995), sí es evidencia."""
    itunes = [itunes_result("El Cantante", "Héctor Lavoe", "El Cantante de los Cantantes", 622_000, year="1969")]
    mb = _mb_compilations("El Cantante", "Héctor Lavoe", 622_000, [("Salsa Hits", "1995", "1978")])
    r, _ = run_both(tmp_path, itunes, mb, title="El Cantante", artist="Héctor Lavoe", duration_s=622)
    assert r.status == "review" and "1978" in r.message


def test_later_single_does_not_replace_the_album(tmp_path):
    """Butterfly: iTunes da 'The Gift of Game' (1999); MusicBrainz trae recopilatorios y el sencillo 'Drowning'
    (2002, pista 3 de 3). El sencillo no prueba que 1999 sea imposible ni reemplaza al álbum."""
    itunes = [itunes_result("Butterfly", "Crazy Town", "The Gift of Game", 216_733, year="1999", track=6)]
    itunes[0]["trackCount"] = 14
    mb = _mb_compilations("Butterfly", "Crazy Town", 216_000, [("I Love the 90s", "2011", "2011")])
    mb["recordings"].append({"id": "single", "title": "Butterfly", "length": 215_640, "first-release-date": "2002",
                             "artist-credit": [{"name": "Crazy Town"}],
                             "releases": [mb_rel(9, "Drowning", kind="Single", count=3, date="2002")]})
    r, plan = run_both(tmp_path, itunes, mb, norm_title="Butterfly", norm_artist="Crazy Town", duration_s=217)
    assert r.status == "matched" and r.candidate.album == "The Gift of Game"
    assert plan.actions[0].changes["year"] == [None, "1999"]


# ---------- Biblioteca completa del usuario (71 M4A, 17-dic-2026) ----------

def test_remaster_tags_do_not_hide_the_song():
    from simply_music.matching import search_title, title_sim
    assert search_title("To Be With You (2010 Remastered Version)") == "To Be With You"
    assert search_title("Hold My Hand (2019 Remaster)") == "Hold My Hand"
    assert search_title("California Love (Original Version) (feat. Roger Troutman & Dr. Dre)") == \
        "California Love (feat. Roger Troutman & Dr. Dre)"
    assert search_title("Higher - Remastered 2011") == "Higher"
    assert search_title("Live and Let Die") == "Live and Let Die"
    assert title_sim("Never Let You Go (2008 Remaster)", "Never Let You Go") == 1.0
    assert title_sim("Hypnotize (2014 Remaster)", "Hypnotize [2016 Remaster]") == 1.0
    assert title_sim("Hold My Hand (2019 Remaster)", "Hold My Hand (1990 Version)") < 0.85   # otra versión


def test_remastered_title_matches_the_album(tmp_path):
    """Third Eye Blind: el archivo dice '(2008 Remaster)'; iTunes, 'Never Let You Go' en 'Blue'."""
    r, plan = _match(tmp_path, [_it("Blue", "1999", 4, 13, title="Never Let You Go", artist="Third Eye Blind",
                                    ms=237_240)], "Never Let You Go (2008 Remaster)", "Third Eye Blind", 237)
    assert r.status == "matched" and r.candidate.album == "Blue"


def test_singles_collections_are_compilations():
    assert is_compilation(Candidate("i", "x", album="Ace of Base: Singles of the 90s"))
    assert is_compilation(Candidate("i", "x", album="The Singles 1992-2003"))
    assert not is_compilation(Candidate("i", "x", album="Singles"))   # disco llamado así (soundtrack de 1992)... sin artista


def test_album_remaster_beats_single_and_ep():
    """The Sign: entre sencillo, EP y el álbum remasterizado, el álbum."""
    ep = Candidate("i", "The Sign", album="The Sign (The Remixes) - EP", year="1993", track_count=5)
    single = Candidate("i", "The Sign", album="The Sign - Single", year="1993", track_count=1)
    remaster = Candidate("i", "The Sign", album="The Sign (2015 Remastered Version)", year="1993", track_count=13)
    assert min([ep, single, remaster], key=preference) is remaster


def test_earliest_known_date_decides_if_a_year_is_impossible(tmp_path):
    """Hotstepper y Return of the Mack: un recopilatorio de 2002 dice '1a publicación 2000', pero el sencillo
    de MusicBrainz es de 1994: se usa la fecha más antigua conocida, y 1994 es posible."""
    itunes = [itunes_result("Here Comes the Hotstepper (Heartical Mix)", "Ini Kamoze", "Here Comes the Hotstepper",
                            250_467, year="1994", track=3)]
    itunes[0]["trackCount"] = 12
    mb = _mb_compilations("Here Comes the Hotstepper (Heartical mix)", "Ini Kamoze", 250_800,
                          [("Party Central", "2002", "2000"), ("Pop Toppers", "1999", "1999")])
    mb["recordings"].append({"id": "s", "title": "Here Comes The Hotstepper (Heartical Mix)", "length": 253_000,
                             "first-release-date": "1994", "artist-credit": [{"name": "Ini Kamoze"}],
                             "releases": [mb_rel(9, "Here Comes The Hotstepper", kind="Single", count=6, date="1994")]})
    r, plan = run_both(tmp_path, itunes, mb, norm_title="Here Comes the Hotstepper (Heartical Mix)",
                       norm_artist="Ini Kamoze", duration_s=251)
    assert r.status == "matched" and r.candidate.album == "Here Comes the Hotstepper"
    assert plan.actions[0].changes["year"] == [None, "1994"]


def test_truncated_m4a_says_it_is_incomplete(tmp_path, m4a):
    from simply_music.scanner import scan
    p = m4a(tmp_path / "in/Matchbox Twenty - Back 2 Good.m4a", seconds=20)
    p.write_bytes(p.read_bytes()[:-50_000])                                # descarga cortada
    tracks, errors = scan(tmp_path / "in")[:2]
    assert tracks == [] and "incompleto" in errors[0][1]
