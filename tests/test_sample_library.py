import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from make_sample_library import SAMPLES, build  # noqa: E402

from simply_music.dedupe import find_duplicates
from simply_music.normalize import normalize_tracks
from simply_music.scanner import scan
from test_phase3 import make_cfg


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    root = tmp_path_factory.mktemp("lib") / "in"
    build(root)
    return root


def test_sample_library_covers_required_cases(library, tmp_path):
    tracks, errors = scan(library)
    assert errors == [] and len(tracks) == len(SAMPLES) == 15
    normalize_tracks(tracks, make_cfg(library.parent))
    by = {t.path.name: t for t in tracks}

    assert by["Pedro Navaja.mp3"].has_cover
    assert {t.bitrate_kbps for t in tracks} == {64, 128, 192, 320}
    assert by["Daddy Yankee - Gasolina.mp3"].artist is None                      # sin etiquetas
    assert by["Daddy Yankee - Gasolina.mp3"].norm_artist == "Daddy Yankee"       # sale del nombre
    assert by["audio_0042.mp3"].norm_artist == "Artista Desconocido"
    assert by["Despacito.mp3"].norm_artist == "Luis Fonsi"
    assert by["Bailando.mp3"].norm_artist == "Enrique Iglesias"
    assert by["Héctor Lavoe - El Cantante.mp3"].norm_artist == "Héctor Lavoe"

    groups = find_duplicates(tracks, make_cfg(library.parent))
    summary = sorted((g.reason, g.keeper.path.name, sorted(d.path.name for d in g.duplicates)) for g in groups)
    assert ("exact", "Tití Me Preguntó.mp3", ["Tití Me Preguntó (copia).mp3"]) in summary
    assert ("similar", "Tití Me Preguntó.mp3", ["Titi me pregunto 128.mp3"]) in summary
    assert ("similar", "track07.mp3", ["Vivir Mi Vida (dup 64k).mp3"]) in summary
    assert len(groups) == 3                                       # la versión en vivo NO es duplicado


def test_refuses_to_write_into_non_empty_folder(library):
    with pytest.raises(SystemExit):
        build(library)
