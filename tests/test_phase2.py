from pathlib import Path

from simply_music.config import load_config
from simply_music.dedupe import find_duplicates
from simply_music.models import Track
from simply_music.normalize import clean, guess_from_filename, key, normalize_tracks, safe_path_part, title_key
from simply_music.scanner import audio_hash, scan


def cfg(tmp_path, **over):
    return load_config(input_dir=tmp_path / "in", output_dir=tmp_path / "out", **over)


# ---------- Escáner ----------

def test_audio_hash_ignores_tags(tmp_path, mp3):
    a = mp3(tmp_path / "a.mp3", title="Uno", artist="X")
    b = mp3(tmp_path / "b.mp3", title="Otro nombre", artist="Y", cover=True)
    c = mp3(tmp_path / "c.mp3", seed=2, title="Uno", artist="X")
    assert a.read_bytes() != b.read_bytes()
    assert audio_hash(a) == audio_hash(b)
    assert audio_hash(a) != audio_hash(c)


def test_scan_reads_tags_tech_data_and_reports_broken_files(tmp_path, mp3):
    root = tmp_path / "in"
    mp3(root / "sub" / "Song.MP3", seconds=10, kbps=320,
        title="Song", artist="Artist", album="Album", track="3/12", cover=True)
    (root / "roto.mp3").write_bytes(b"esto no es audio")
    (root / "nota.txt").write_text("ignorar")

    tracks, errors = scan(root)
    assert len(tracks) == 1 and len(errors) == 1
    t = tracks[0]
    assert (t.title, t.artist, t.album, t.track_no) == ("Song", "Artist", "Album", 3)
    assert t.has_cover and t.bitrate_kbps == 320
    assert 9.5 < t.duration_s < 10.5
    assert t.missing == ["album_artist", "year", "genre"]
    assert errors[0][0].name == "roto.mp3"


# ---------- Normalizador ----------

def test_text_helpers():
    assert clean("  Bad   Bunny ") == "Bad Bunny"
    assert key("Héctor  LAVOE!") == key("hector lavoe") == "hector lavoe"
    assert title_key("Tití Me Preguntó (feat. Alguien)") == title_key("titi me pregunto")
    assert safe_path_part('AC/DC: "Live"? ') == "AC_DC - _Live__"
    assert safe_path_part("El tren de los momentos: En vivo") == "El tren de los momentos - En vivo"
    assert safe_path_part("...") == "_"


def test_guess_from_filename():
    assert guess_from_filename("01 - Daddy Yankee - Gasolina") == ("Daddy Yankee", "Gasolina")
    assert guess_from_filename("Gasolina") == (None, "Gasolina")


def _tracks(*artists):
    return [Track(path=Path(f"{i}.mp3"), title=f"t{i}", artist=a) for i, a in enumerate(artists)]


def test_collaborations_go_to_primary_artist_and_variants_unify(tmp_path):
    ts = _tracks("Bad Bunny feat. Drake", "bad  bunny", "Bad Bunny & J Balvin",
                 "BAD BUNNY ft. Ozuna", "Bad Bunny (feat. Jhay Cortez)")
    normalize_tracks(ts, cfg(tmp_path))
    assert {t.norm_artist for t in ts} == {"Bad Bunny"}


def test_aliases_protect_names_with_separators_and_accents_win_ties(tmp_path):
    c = cfg(tmp_path)
    c["artists"]["aliases"] = {"Earth, Wind & Fire": "Earth, Wind & Fire", "badbunny": "Bad Bunny"}
    ts = _tracks("Earth, Wind & Fire", "BadBunny", "Hector Lavoe", "Héctor Lavoe", None)
    ts[-1].path = Path("Rubén Blades - Pedro Navaja.mp3")
    ts[-1].title = None
    normalize_tracks(ts, c)
    assert [t.norm_artist for t in ts] == ["Earth, Wind & Fire", "Bad Bunny",
                                          "Héctor Lavoe", "Héctor Lavoe", "Rubén Blades"]
    assert ts[-1].norm_title == "Pedro Navaja"


def test_separate_mode_keeps_collab_as_its_own_artist(tmp_path):
    ts = _tracks("Bad Bunny feat. Drake")
    normalize_tracks(ts, cfg(tmp_path, artists={"collaborations": "separate"}))
    assert ts[0].norm_artist == "Bad Bunny feat. Drake"


# ---------- Duplicados ----------

def _scan_and_dedupe(tmp_path, c=None):
    c = c or cfg(tmp_path)
    tracks, _ = scan(tmp_path / "in")
    normalize_tracks(tracks, c)
    return find_duplicates(tracks, c)


def test_exact_duplicate_found_even_with_different_tags(tmp_path, mp3):
    import os
    mp3(tmp_path / "in/a/song.mp3", title="Song", artist="A")
    copy = mp3(tmp_path / "in/b/copia de song.mp3", title="Song", artist="B")
    os.utime(copy, (2e9, 2e9))                        # la copia es más nueva
    groups = _scan_and_dedupe(tmp_path)
    assert len(groups) == 1 and groups[0].reason == "exact"
    assert groups[0].keeper.path.name == "song.mp3"   # mismo audio y tamaño: gana el más antiguo


def test_similar_keeps_highest_bitrate(tmp_path, mp3):
    mp3(tmp_path / "in/low.mp3", kbps=128, seed=1, title="Gasolina", artist="Daddy Yankee")
    mp3(tmp_path / "in/high.mp3", kbps=320, seed=2, title="GASOLINA", artist="daddy yankee")
    mp3(tmp_path / "in/mid.mp3", kbps=192, seed=3, title="Gasolina (feat. Nadie)",
        artist="Daddy Yankee ft. Nadie")
    groups = _scan_and_dedupe(tmp_path)
    assert len(groups) == 1 and groups[0].reason == "similar"
    assert groups[0].keeper.path.name == "high.mp3"
    assert {t.path.name for t in groups[0].duplicates} == {"low.mp3", "mid.mp3"}


def test_not_duplicates_when_duration_differs_or_artist_unknown(tmp_path, mp3):
    mp3(tmp_path / "in/live.mp3", seconds=3, seed=1, title="Song", artist="A")
    mp3(tmp_path / "in/extended.mp3", seconds=12, seed=2, title="Song", artist="A")
    mp3(tmp_path / "in/x1.mp3", seed=3, title="Intro")     # sin artista
    mp3(tmp_path / "in/x2.mp3", seed=4, title="Intro")     # sin artista
    assert _scan_and_dedupe(tmp_path) == []


def test_similar_detection_can_be_turned_off(tmp_path, mp3):
    mp3(tmp_path / "in/a.mp3", seed=1, title="Song", artist="A")
    mp3(tmp_path / "in/b.mp3", seed=2, title="Song", artist="A")
    c = cfg(tmp_path, duplicates={"similar": False})
    assert _scan_and_dedupe(tmp_path, c) == []


def test_scan_refuses_missing_or_unreadable_folder(tmp_path):
    import os

    import pytest
    with pytest.raises(FileNotFoundError):
        scan(tmp_path / "no-existe")
    locked = tmp_path / "locked"
    locked.mkdir()
    os.chmod(locked, 0)
    try:
        if os.access(locked, os.R_OK):   # como root no se puede bloquear: se omite esa parte
            pytest.skip("el usuario actual ignora permisos")
        with pytest.raises(PermissionError):
            scan(locked)
    finally:
        os.chmod(locked, 0o755)


def test_all_caps_or_lowercase_variant_never_wins_a_tie(tmp_path):
    for variants in (["BAD BUNNY", "Bad Bunny"], ["bad bunny", "Bad Bunny"], ["Bad Bunny", "BAD BUNNY"]):
        ts = _tracks(*variants)
        normalize_tracks(ts, cfg(tmp_path))
        assert {t.norm_artist for t in ts} == {"Bad Bunny"}
