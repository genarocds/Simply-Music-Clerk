"""Pruebas de la estabilización de la Fase 3: robustez, seguridad y compatibilidad con Android."""
import io
import json
import os
import struct
import zlib
from pathlib import Path

import pytest
import requests
from mutagen.id3 import ID3
from PIL import Image

from simply_music.artwork import ArtworkError, prepare_image
from simply_music.cache import JsonCache, atomic_write_bytes
from simply_music.http import HttpError
from simply_music.models import Plan, Track
from simply_music.normalize import normalize_tracks, safe_path_part
from simply_music.providers import ITunesProvider, MusicBrainzProvider, Query
from simply_music.scanner import scan
from simply_music.tagger import ProtectedPathError, apply_tags, embed_cover

from fakes import FakeResponse, image_bytes
from test_phase3 import ITUNES_OK, make_cfg, make_enricher, make_http


# ---------- Red: cualquier fallo de requests se vuelve HttpError ----------

class CutResponse(FakeResponse):
    def iter_content(self, size):
        yield b"x" * 10
        raise requests.exceptions.ChunkedEncodingError("conexión cortada")


@pytest.mark.parametrize("routes,call", [
    ({"img": CutResponse(body=b"xx")}, lambda h: h.get_bytes("https://img/a", 1000)),
    ({"api": requests.exceptions.TooManyRedirects("bucle")}, lambda h: h.get_json("https://api/a")),
    ({"api": requests.exceptions.InvalidURL("mala")}, lambda h: h.get_json("https://api/a")),
])
def test_any_requests_failure_becomes_http_error(routes, call):
    with pytest.raises(HttpError):
        call(make_http(routes, retries=0))


# ---------- Respuestas de API mal formadas ----------

@pytest.mark.parametrize("payload", [
    [], "texto", None, {"results": "no-lista"},
    {"results": [None, 5, {"wrapperType": "track", "kind": "song", "trackName": "x", "trackTimeMillis": "abc"}]},
])
def test_itunes_malformed_payloads_do_not_crash(payload):
    out = ITunesProvider.parse(payload)
    assert isinstance(out, list)
    assert all(c.duration_s is None for c in out)


def test_itunes_rejects_non_https_artwork_url():
    [c] = ITunesProvider.parse({"results": [{"wrapperType": "track", "kind": "song", "trackName": "x",
                                             "artworkUrl100": "file:///etc/passwd"}]})
    assert c.artwork_url is None


@pytest.mark.parametrize("payload", [
    [], {"recordings": "x"},
    {"recordings": [{"title": "x", "releases": ["texto", 3], "artist-credit": "raro", "length": "abc"}]},
    {"recordings": [{"title": "x", "releases": [{"id": "../../etc", "title": "A"}]}]},
])
def test_musicbrainz_malformed_payloads_do_not_crash(payload):
    out = MusicBrainzProvider.parse(payload)
    assert all(c.artwork_url is None for c in out)   # un id que no es MBID nunca entra en una URL


def test_one_bad_track_does_not_stop_the_run(tmp_path, monkeypatch):
    e, _ = make_enricher(tmp_path, ITUNES_OK)
    original = e.match

    def flaky(t):
        if t.title == "rompe":
            raise RuntimeError("dato inesperado")
        return original(t)

    monkeypatch.setattr(e, "match", flaky)
    plan = Plan()
    r1, r2 = e.enrich([Track(Path("in/a.mp3"), title="rompe", artist="x"),
                       Track(Path("in/b.mp3"), title="Tití Me Preguntó", artist="Bad Bunny", duration_s=243)], plan)
    assert r1.status == "error" and "inesperado" in r1.message
    assert r2.status == "matched" and plan.actions


# ---------- Caché ----------

def test_corrupt_cache_entries_are_ignored(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"a": {"t": "ayer", "v": []}, "b": "texto", "c": {"v": 1}}))
    c = JsonCache(path, 60)
    assert c.get("a") == c.get("b") == c.get("c") == (False, None)
    path.write_text("[1, 2]")
    assert JsonCache(path, 60).data == {}


def test_corrupt_cached_candidates_are_refetched_online_and_rejected_offline(tmp_path):
    q = Query("Tití Me Preguntó", "Bad Bunny")
    http = make_http(ITUNES_OK)
    p = ITunesProvider(http, JsonCache(tmp_path / "c.json", 1e9))
    p.search(q)
    key = next(iter(p.cache.data))
    p.cache.data[key]["v"] = [{"campo_inventado": 1}]
    assert p.search(q)[0].album == "Un Verano Sin Ti"       # se volvió a consultar
    assert len(http.session.calls) == 2

    p.cache.data[key]["v"] = "basura"
    off = ITunesProvider(make_http({}, offline=True), p.cache)
    from simply_music.http import OfflineError
    with pytest.raises(OfflineError):
        off.search(q)


def test_atomic_write_leaves_no_temp_files_and_keeps_old_file_on_failure(tmp_path, monkeypatch):
    target = tmp_path / "sub" / "data.bin"
    atomic_write_bytes(target, b"v1")
    assert target.read_bytes() == b"v1"

    def boom(*a):
        raise OSError("disco lleno")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        atomic_write_bytes(target, b"v2")
    assert target.read_bytes() == b"v1"
    assert [p.name for p in target.parent.iterdir()] == ["data.bin"]


def test_interrupted_run_still_saves_cache(tmp_path, monkeypatch):
    e, _ = make_enricher(tmp_path, ITUNES_OK)
    calls = {"n": 0}
    original = e.match

    def stop_on_second(t):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        return original(t)

    monkeypatch.setattr(e, "match", stop_on_second)
    tracks = [Track(Path(f"in/{i}.mp3"), title="Tití Me Preguntó", artist="Bad Bunny", duration_s=243)
              for i in range(3)]
    with pytest.raises(KeyboardInterrupt):
        e.enrich(tracks, Plan())
    saved = json.loads((e.cache.path).read_text())
    assert any(k.startswith("itunes:") for k in saved)


# ---------- Carátulas: memoria acotada ----------

def _png_claiming(w, h):
    buf = io.BytesIO()
    Image.new("1", (8, 8)).save(buf, "PNG")
    b = bytearray(buf.getvalue())
    b[16:24] = struct.pack(">II", w, h)                         # IHDR: ancho y alto
    b[29:33] = struct.pack(">I", zlib.crc32(bytes(b[12:29])))  # CRC válido
    return bytes(b)


@pytest.mark.parametrize("w,h", [(12000, 12000), (20000, 20000), (5000, 5000)])
def test_decompression_bomb_is_rejected_before_decoding(w, h):
    with pytest.raises(ArtworkError, match="demasiado grande"):
        prepare_image(_png_claiming(w, h), 1000, 300)


def test_large_jpeg_is_reduced_without_full_decode():
    data, w, h = prepare_image(image_bytes(3000, 3000), 1000, 300)
    assert (w, h) == (1000, 1000)
    assert Image.open(io.BytesIO(data)).size == (1000, 1000)


def test_truncated_image_is_rejected():
    with pytest.raises(ArtworkError):
        prepare_image(image_bytes(1200, 1200)[:2000], 1000, 300)


# ---------- Escáner: enlaces y archivos especiales ----------

def test_scanner_skips_symlinks_and_special_files(tmp_path, mp3):
    root = tmp_path / "in"
    mp3(root / "real.mp3", title="a", artist="b")
    outside = mp3(tmp_path / "fuera" / "externa.mp3", title="x", artist="y")
    (root / "enlace.mp3").symlink_to(outside)
    (root / "carpeta_enlazada").symlink_to(tmp_path / "fuera", target_is_directory=True)
    os.mkfifo(root / "tuberia.mp3")
    tracks, errors = scan(root)
    assert [t.path.name for t in tracks] == ["real.mp3"]
    reasons = {p.name: msg for p, msg in errors}
    assert "enlace" in reasons["enlace.mp3"] and "normal" in reasons["tuberia.mp3"]
    assert not any("externa" in str(p) for p, _ in errors)   # la carpeta enlazada no se recorre


def test_progress_callback(tmp_path, mp3):
    for i in range(51):
        mp3(tmp_path / "in" / f"{i}.mp3", seconds=0.2, seed=i)
    seen = []
    scan(tmp_path / "in", progress=seen.append)
    assert seen == [50]


# ---------- Nombres en español y rutas ----------

def test_spanish_filenames_and_tags(tmp_path, mp3):
    import unicodedata
    nfd = unicodedata.normalize("NFD", "Héctor Lavoe - El Cantante.mp3")   # tildes "descompuestas"
    mp3(tmp_path / "in" / "Ñandú" / nfd, seconds=1)
    mp3(tmp_path / "in" / "Ñandú" / "Canción de cuna.mp3", seconds=1, seed=2,
        title="Canción de cuna", artist="Niña Pastori")
    tracks, errors = scan(tmp_path / "in")
    normalize_tracks(tracks, make_cfg(tmp_path))
    assert errors == []
    names = sorted((t.norm_artist, t.norm_title) for t in tracks)
    assert names == [("Héctor Lavoe", "El Cantante"), ("Niña Pastori", "Canción de cuna")]
    assert all(unicodedata.is_normalized("NFC", a + b) for a, b in names)


@pytest.mark.parametrize("raw", ["..", "../../etc/passwd", "/root", "a/../../b", "C:\\Windows", " . "])
def test_path_parts_cannot_escape_the_output_folder(raw):
    part = safe_path_part(raw)
    assert "/" not in part and "\\" not in part and part not in (".", "..", "")


# ---------- Protección de originales ----------

def test_tagger_follows_symlinks_into_input_and_refuses(tmp_path, mp3):
    original = mp3(tmp_path / "in/a.mp3", title="a", artist="b")
    trap = tmp_path / "out" / "a.mp3"
    trap.parent.mkdir()
    trap.symlink_to(original)                      # "copia" que en realidad apunta al original
    before = original.read_bytes()
    with pytest.raises(ProtectedPathError):
        apply_tags(trap, {"album": [None, "X"]}, protected=[tmp_path / "in"])
    with pytest.raises(ProtectedPathError):
        embed_cover(trap, b"jpg", protected=[tmp_path / "in"])
    assert original.read_bytes() == before


def test_interrupted_tag_write_leaves_copy_intact(tmp_path, mp3, monkeypatch):
    copy = mp3(tmp_path / "out/a.mp3", title="a", artist="b")
    before = copy.read_bytes()

    def boom(self, *a, **k):
        raise OSError("se cerró la app")

    monkeypatch.setattr(ID3, "save", boom)
    with pytest.raises(OSError):
        apply_tags(copy, {"album": [None, "X"]}, protected=[tmp_path / "in"])
    assert copy.read_bytes() == before
    assert [p.name for p in copy.parent.iterdir()] == ["a.mp3"]   # sin temporales sueltos


def test_full_preview_never_touches_input(tmp_path, mp3):
    from simply_music.analyze import analyze
    root = tmp_path / "in"
    mp3(root / "Bad Bunny - Tití Me Preguntó.mp3", seconds=243)
    mp3(root / "sub" / "otra.mp3", seconds=10, seed=3, title="Otra", artist="Nadie", cover=True)
    snap = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
    e, _ = make_enricher(tmp_path, ITUNES_OK)
    analyze(e.cfg, enricher=e)
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()} == snap
    assert not any(p.suffix == ".tmp" for p in root.rglob("*"))


def test_tag_write_is_fsynced_before_replace(tmp_path, mp3, monkeypatch):
    copy = mp3(tmp_path / "out/a.mp3", title="a", artist="b")
    events = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (events.append(("fsync", os.readlink(f"/proc/self/fd/{fd}"))),
                                                  real_fsync(fd)))
    monkeypatch.setattr(os, "replace", lambda a, b: (events.append(("replace", str(a))), real_replace(a, b)))
    apply_tags(copy, {"album": [None, "Comedia"]}, protected=[tmp_path / "in"])
    (k1, synced), (k2, replaced) = events
    assert (k1, k2) == ("fsync", "replace") and synced == replaced    # el temporal, antes de cambiarlo
    assert str(ID3(copy)["TALB"]) == "Comedia"
    assert [p.name for p in copy.parent.iterdir()] == ["a.mp3"]


def test_fsync_failure_keeps_copy_and_removes_temp(tmp_path, mp3, monkeypatch):
    copy = mp3(tmp_path / "out/a.mp3", title="a", artist="b")
    before = copy.read_bytes()

    def boom(fd):
        raise OSError("error de E/S")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError):
        embed_cover(copy, image_bytes(400, 400), protected=[tmp_path / "in"])
    assert copy.read_bytes() == before
    assert [p.name for p in copy.parent.iterdir()] == ["a.mp3"]


def test_docs_do_not_quote_tilde_paths():
    """Entre comillas Bash no expande '~': las instrucciones deben usar $HOME."""
    import re
    root = Path(__file__).resolve().parents[1]
    for doc in [root / "README.md", *sorted((root / "docs").glob("*.md"))]:
        bad = [ln for ln in doc.read_text(encoding="utf-8").splitlines() if re.search(r"[\"']~/", ln)]
        assert bad == [], f"{doc.name}: {bad}"
