"""Soporte M4A (AAC): lectura, hash solo del audio, etiquetas y carátula en la copia, originales intactos."""
from mutagen.mp4 import MP4
from test_phase3 import ITUNES_OK, make_enricher
from test_phase4 import plan_for, snapshot

from simply_music.executor import Executor, undo
from simply_music.organizer import render
from simply_music.scanner import audio_hash, is_m4a, read_track, scan
from simply_music.tagger import apply_tags, embed_cover


def test_scan_reads_m4a_and_mp3(tmp_path, m4a, mp3):
    m4a(tmp_path / "in/90s Radio/Artista - Canción.m4a", seconds=243, kbps=64)
    mp3(tmp_path / "in/otra.mp3")
    (tmp_path / "in/notas.txt").write_text("x")
    tracks, errors = scan(tmp_path / "in")[:2]
    assert errors == [] and sorted(t.path.suffix for t in tracks) == [".m4a", ".mp3"]
    t = next(t for t in tracks if t.path.suffix == ".m4a")
    assert (t.bitrate_kbps, t.duration_s, t.title, t.has_cover) == (64, 243.0, None, False)


def test_tags_and_cover_do_not_change_the_audio_hash(tmp_path, m4a):
    a = m4a(tmp_path / "a.m4a", seconds=10, seed=3)
    b = m4a(tmp_path / "b.m4a", seconds=10, seed=3)
    apply_tags(b, {"title": [None, "Título"], "track_no": [None, "4/12"], "album": [None, "Álbum"]}, [])
    assert embed_cover(b, b"\xff\xd8\xff\xe0jpeg", []) is True
    assert embed_cover(b, b"\xff\xd8otra", []) is False                       # no reemplaza sin permiso
    assert a.read_bytes() != b.read_bytes() and audio_hash(a) == audio_hash(b)
    assert audio_hash(a) != audio_hash(m4a(tmp_path / "c.m4a", seconds=10, seed=4))
    t = read_track(b)
    assert (t.title, t.album, t.track_no, t.has_cover) == ("Título", "Álbum", 4, True)


def test_format_is_detected_by_content_not_extension(tmp_path, m4a, mp3):
    """El ejecutor trabaja sobre temporales '.tmp': no deben recibir etiquetas ID3."""
    tmp = m4a(tmp_path / "x.m4a")
    tmp = tmp.rename(tmp_path / ".x.m4a.123.tmp")
    assert is_m4a(tmp) and not is_m4a(mp3(tmp_path / "y.mp3"))
    apply_tags(tmp, {"album": [None, "A"]}, [])
    assert MP4(tmp).tags["\xa9alb"] == ["A"]


def test_render_keeps_the_original_extension():
    v = {"artist": "Bad Bunny", "album": None, "title": "Tití", "track": None}
    assert str(render("{artist}/{artist} - {title}.mp3", v, ".m4a")) == "Bad Bunny/Bad Bunny - Tití.m4a"
    assert str(render("{artist}/{title}", v, ".M4A")) == "Bad Bunny/Tití.m4a"


def test_apply_on_untagged_m4a_like_the_users_phone(tmp_path, m4a):
    """Archivos 'Artista - Título.m4a' sin etiquetas: la copia se organiza, se etiqueta y lleva carátula."""
    m4a(tmp_path / "in/Bad Bunny - Tití Me Preguntó.m4a", seconds=243, kbps=64, seed=4)
    m4a(tmp_path / "in/90s Radio/Bad Bunny - Tití Me Preguntó.m4a", seconds=243, kbps=64, seed=4)  # duplicado
    before = snapshot(tmp_path / "in")
    e, _ = make_enricher(tmp_path, ITUNES_OK)
    plan, _, errors = plan_for(e.cfg, enricher=e)
    s = Executor(e.cfg, run_id="r1").run(plan)
    assert errors == [] and s.errors == [] and dict(s.counts) == {"copy": 1, "quarantine": 1, "cover_jpg": 1}

    out = e.cfg["output_dir"]
    lib = out / "Bad Bunny/Un Verano Sin Ti/05 - Tití Me Preguntó.m4a"
    tags = MP4(lib).tags
    assert tags["\xa9alb"] == ["Un Verano Sin Ti"] and tags["trkn"] == [(5, 0)] and tags["covr"]
    assert audio_hash(lib) == audio_hash(tmp_path / "in/Bad Bunny - Tití Me Preguntó.m4a")
    assert (lib.parent / "cover.jpg").exists()
    q = [p for p in (out / "_duplicates_quarantine").rglob("*") if p.is_file()]
    assert [p.suffix for p in q] == [".m4a"]
    assert snapshot(tmp_path / "in") == before                                     # originales intactos

    moved = [r for r in undo(e.cfg, "r1", apply=True) if r[1] == "movido a la papelera"]
    assert len(moved) == 3 and not lib.exists()
    assert snapshot(tmp_path / "in") == before


def test_protected_m4a_is_reported_not_copied(tmp_path, m4a):
    p = m4a(tmp_path / "in/drm.m4a")
    p.write_bytes(p.read_bytes().replace(b"mp4a", b"drms"))                     # códec protegido (iTunes DRM)
    tracks, errors = scan(tmp_path / "in")[:2]
    assert tracks == [] and "protegido" in errors[0][1]


def test_undo_hint_names_the_output_and_wrong_output_is_explained(tmp_path, m4a, capsys):
    """En el teléfono, 'undo' sin --output buscó en la salida de config.local.yaml y no encontró la corrida."""
    from simply_music import cli
    m4a(tmp_path / "in/Artista - Canción.m4a")
    out = tmp_path / "salida prueba"
    cli.main(["--input", str(tmp_path / "in"), "--output", str(out), "--offline", "--apply", "--yes"])
    hint = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("Para deshacer"))
    assert f'--output "{out.resolve()}"' in hint
    run_id = hint.split()[3]
    assert cli.main(["undo", run_id, "--output", str(tmp_path / "otra")]) == 1
    assert "--output" in capsys.readouterr().out


def test_excluded_names_are_not_scanned(tmp_path, m4a):
    m4a(tmp_path / "in/Pandora Alternative - Curator Message.m4a")
    m4a(tmp_path / "in/Artista - Canción.m4a", seed=2)
    tracks, errors = scan(tmp_path / "in", exclude=["*curator message*"])
    assert [t.path.name for t in tracks] == ["Artista - Canción.m4a"] and errors == []
    from simply_music.config import load_config
    assert load_config(None)["exclude"] == ["*Curator Message*"]
