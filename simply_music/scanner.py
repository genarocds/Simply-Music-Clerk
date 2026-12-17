"""Escaneo recursivo de .mp3 y .m4a: etiquetas (ID3 / MP4) + datos técnicos + hash del audio."""
from __future__ import annotations

import fnmatch
import hashlib
import os
import stat
from pathlib import Path

from mutagen.mp3 import MP3
from mutagen.mp4 import MP4

from .models import Track

CHUNK = 1 << 20  # 1 MB: memoria constante aunque el archivo sea grande
AUDIO_EXTENSIONS = (".mp3", ".m4a")
_AAC_OR_ALAC = ("mp4a", "alac")   # cualquier otro códec en un .m4a (p. ej. protegido con DRM) se omite


class UnsupportedAudioError(ValueError):
    pass


def is_m4a(path: str | Path) -> bool:
    """Por contenido (caja 'ftyp'), no por extensión: el ejecutor trabaja sobre temporales '.tmp'."""
    with open(path, "rb") as f:
        return f.read(8)[4:8] == b"ftyp"


def _mp4_media_ranges(f, size: int) -> list[tuple[int, int]]:
    """(inicio, fin) de cada caja 'mdat' de primer nivel: el audio. Las etiquetas viven en 'moov'."""
    ranges, pos = [], 0
    while pos + 8 <= size:
        f.seek(pos)
        head = f.read(8)
        box_size, kind = int.from_bytes(head[:4], "big"), head[4:8]
        header = 8
        if box_size == 1:                                   # tamaño de 64 bits
            box_size, header = int.from_bytes(f.read(8), "big"), 16
        elif box_size == 0:                                 # hasta el final del archivo
            box_size = size - pos
        if box_size < header:
            raise UnsupportedAudioError("estructura MP4 dañada")
        if pos + box_size > size:
            missing = (pos + box_size - size) // 1024
            raise UnsupportedAudioError(f"archivo incompleto: le faltan {missing} KB (¿descarga cortada?)")
        if kind == b"mdat":
            ranges.append((pos + header, pos + box_size))
        pos += box_size
    if not ranges:
        raise UnsupportedAudioError("el M4A no contiene audio ('mdat')")
    return ranges


def audio_hash(path: str | Path) -> str:
    """SHA-256 solo del audio, sin las etiquetas: dos copias con etiquetas distintas siguen contando
    como duplicado exacto. MP3: ignora la ID3v2 inicial y la ID3v1 final. M4A: solo las cajas 'mdat'."""
    if is_m4a(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for start, end in _mp4_media_ranges(f, os.fstat(f.fileno()).st_size):
                f.seek(start)
                remaining = end - start
                while remaining:
                    block = f.read(min(CHUNK, remaining))
                    if not block:
                        break
                    h.update(block)
                    remaining -= len(block)
        return h.hexdigest()
    return _mp3_audio_hash(path)


def _mp3_audio_hash(path: str | Path) -> str:
    """SHA-256 del MP3 sin la etiqueta ID3v2 inicial ni la ID3v1 final,
    así dos copias con etiquetas distintas siguen contando como duplicado exacto.
    shortcut: no salta etiquetas APEv2 ni ID3v2 repetidas; raras en MP3, ampliar si aparecen."""
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        start, end = 0, size
        head = f.read(10)
        if len(head) == 10 and head[:3] == b"ID3":
            tag_size = (head[6] << 21) | (head[7] << 14) | (head[8] << 7) | head[9]
            start = 10 + tag_size + (10 if head[5] & 0x10 else 0)  # +footer si existe
        if size >= 128:
            f.seek(size - 128)
            if f.read(3) == b"TAG":
                end = size - 128
        h = hashlib.sha256()
        f.seek(start)
        remaining = max(0, end - start)
        while remaining:
            block = f.read(min(CHUNK, remaining))
            if not block:
                break
            h.update(block)
            remaining -= len(block)
    return h.hexdigest()


def _text(tags, key: str) -> str | None:
    frame = tags.get(key) if tags else None
    if not frame or not getattr(frame, "text", None):
        return None
    value = str(frame.text[0]).strip()
    return value or None


def _genre(tags) -> str | None:
    """TCON puede traer el código numérico de ID3v1 ("(13)", "17"); mutagen lo traduce a nombre."""
    frame = tags.get("TCON") if tags else None
    genres = [g.strip() for g in (frame.genres if frame else []) if g.strip()]
    return genres[0] if genres else None


def _track_no(raw: str | None) -> int | None:
    if not raw:
        return None
    try:
        return int(raw.split("/")[0])
    except ValueError:
        return None


MP4_KEYS = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "album_artist": "aART",
            "year": "\xa9day", "track_no": "trkn", "genre": "\xa9gen"}


def _mp4_text(tags, key: str) -> str | None:
    values = tags.get(key) if tags else None
    value = str(values[0]).strip() if values else ""
    return value or None


def _read_m4a(path: Path) -> Track:
    audio = MP4(path)
    codec = str(getattr(audio.info, "codec", "") or "")
    if not codec.startswith(_AAC_OR_ALAC):
        raise UnsupportedAudioError(f"códec no admitido o protegido: {codec or 'desconocido'}")
    tags = audio.tags
    fields = {f: _mp4_text(tags, k) for f, k in MP4_KEYS.items() if f != "track_no"}
    trkn = tags.get("trkn") if tags else None
    stat = path.stat()
    return Track(
        path=path,
        title=fields["title"], artist=fields["artist"], album=fields["album"],
        album_artist=fields["album_artist"],
        year=fields["year"][:4] if fields["year"] else None,
        track_no=(trkn[0][0] or None) if trkn else None,
        genre=fields["genre"],
        has_cover=bool(tags and tags.get("covr")),
        bitrate_kbps=round(audio.info.bitrate / 1000),
        duration_s=round(audio.info.length, 2),
        size_bytes=stat.st_size,
        mtime=stat.st_mtime,
        audio_hash=audio_hash(path),
    )


def read_track(path: str | Path) -> Track:
    path = Path(path)
    if is_m4a(path):
        return _read_m4a(path)
    audio = MP3(path)
    tags = audio.tags
    year = _text(tags, "TDRC")
    stat = path.stat()
    return Track(
        path=path,
        title=_text(tags, "TIT2"),
        artist=_text(tags, "TPE1"),
        album=_text(tags, "TALB"),
        album_artist=_text(tags, "TPE2"),
        year=year[:4] if year else None,
        track_no=_track_no(_text(tags, "TRCK")),
        genre=_genre(tags),
        has_cover=bool(tags) and any(k.startswith("APIC") for k in tags.keys()),
        bitrate_kbps=round(audio.info.bitrate / 1000),
        duration_s=round(audio.info.length, 2),
        size_bytes=stat.st_size,
        mtime=stat.st_mtime,
        audio_hash=audio_hash(path),
    )


def scan(input_dir: str | Path, progress=None, exclude=()) -> tuple[list[Track], list[tuple[Path, str]]]:
    """Devuelve (pistas leídas, errores). Un archivo dañado se reporta y no detiene el escaneo.
    Enlaces simbólicos: no se siguen (ni carpetas ni archivos), así nada fuera de input_dir entra al plan."""
    input_dir = Path(input_dir)
    if not input_dir.is_dir():
        raise FileNotFoundError(f"no existe la carpeta {input_dir}")
    if not os.access(input_dir, os.R_OK | os.X_OK):
        raise PermissionError(f"sin permiso para leer {input_dir}")
    tracks: list[Track] = []
    errors: list[tuple[Path, str]] = []

    def on_error(e: OSError) -> None:   # subcarpeta sin permiso: se reporta, no se ignora
        errors.append((Path(e.filename or input_dir), f"{type(e).__name__}: {e.strerror}"))

    for root, dirs, files in os.walk(input_dir, onerror=on_error):
        dirs.sort()
        for name in sorted(files):
            if not name.lower().endswith(AUDIO_EXTENSIONS):
                continue
            if any(fnmatch.fnmatch(name.lower(), pat.lower()) for pat in exclude):
                continue
            p = Path(root) / name
            try:
                st = os.lstat(p)
                if stat.S_ISLNK(st.st_mode):
                    errors.append((p, "enlace simbólico omitido"))
                    continue
                if not stat.S_ISREG(st.st_mode):   # una tubería (FIFO) llamada .mp3 colgaría la lectura
                    errors.append((p, "no es un archivo normal, omitido"))
                    continue
                tracks.append(read_track(p))
                if progress and len(tracks) % 50 == 0:
                    progress(len(tracks))
            except Exception as e:  # mutagen lanza varios tipos; todos significan "no se pudo leer"
                errors.append((p, f"{type(e).__name__}: {e}"))
    return tracks, errors
