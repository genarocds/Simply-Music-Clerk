"""Calibración con los resultados reales de la primera prueba en Termux (16-dic-2026)."""
from pathlib import Path

import pytest

from simply_music.matching import album_core, is_compilation, preference
from simply_music.models import ActionType, Plan, Track
from simply_music.providers import Candidate, MusicBrainzProvider

from fakes import FakeResponse, image_bytes, itunes_result
from test_phase3 import make_enricher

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
    a = itunes_result("Tití Me Preguntó", "Bad Bunny", "Un Verano Sin Ti", 243_700, year="2022")
    b = itunes_result("Tití Me Preguntó", "Bad Bunny", "Otro Disco", 243_700, year="2022")
    mp3(tmp_path / "in/Bad Bunny - Tití Me Preguntó.mp3", seconds=243)
    e, _ = make_enricher(tmp_path, {"itunes.apple.com": FakeResponse(body={"results": [a, b]}), **MB_EMPTY})
    _, _, _, _, results = an.analyze(e.cfg, enricher=e)
    assert results[0].status == "review"
    assert results[0].alternatives[0][1].album in {"Otro Disco", "Un Verano Sin Ti"}
