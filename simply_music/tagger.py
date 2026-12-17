"""Escritura de etiquetas y carátula: ID3/APIC en MP3, átomos MP4/covr en M4A.

Solo se usa sobre COPIAS en output_dir (Fase 4). Cada función recibe las carpetas protegidas
y se niega a tocar cualquier archivo dentro de ellas: input_dir es de solo lectura para la app."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover

from .cache import atomic_write_bytes
from .scanner import MP4_KEYS, is_m4a

FRAMES = {"title": TIT2, "artist": TPE1, "album": TALB, "album_artist": TPE2,
          "year": TDRC, "track_no": TRCK, "genre": TCON}


class ProtectedPathError(PermissionError):
    pass


def guard(path: str | Path, protected: list[Path]) -> Path:
    p = Path(path).resolve()
    for root in protected:
        root = Path(root).resolve()
        if p == root or root in p.parents:
            raise ProtectedPathError(f"{p} está dentro de una carpeta protegida ({root})")
    return p


def _load(path: Path) -> ID3:
    try:
        return ID3(path)
    except ID3NoHeaderError:
        return ID3()


def _edit_atomic(path: Path, edit) -> None:
    """mutagen reescribe el archivo en su sitio; si se corta a mitad, la copia queda dañada.
    Se edita un temporal (edit(tmp)), se fuerza a disco y se cambia de golpe."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".tmp")
    os.close(fd)
    try:
        shutil.copy2(path, tmp)
        edit(Path(tmp))
        with open(tmp, "r+b") as f:    # a disco antes del cambio: si se va la batería, no queda un archivo vacío
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _save_id3(tags: ID3):
    # ID3v2.3: lo leen todos los reproductores de Android; tildes en UTF-16
    return lambda tmp: tags.save(tmp, v2_version=3)


def _load_mp4(path: Path) -> MP4:
    audio = MP4(path)
    if audio.tags is None:
        audio.add_tags()
    return audio


def _mp4_value(field: str, value):
    if field == "track_no":
        return [(int(str(value).split("/")[0]), 0)]
    return [str(value)]


def apply_tags(path, changes: dict[str, list], protected: list[Path]) -> None:
    """changes = {"album": [viejo, nuevo], ...} tal como lo propone el enriquecedor."""
    p = guard(path, protected)
    if is_m4a(p):
        def edit(tmp: Path) -> None:
            audio = _load_mp4(tmp)
            for field, (_old, new) in changes.items():
                audio.tags[MP4_KEYS[field]] = _mp4_value(field, new)
            audio.save()
        _edit_atomic(p, edit)
        return
    tags = _load(p)
    for field, (_old, new) in changes.items():
        frame = FRAMES[field]
        tags.setall(frame.__name__, [frame(encoding=3, text=[str(new)])])
    _edit_atomic(p, _save_id3(tags))


def embed_cover(path, jpeg: bytes, protected: list[Path], replace: bool = False) -> bool:
    """Devuelve False si ya había carátula y no se autorizó reemplazarla."""
    p = guard(path, protected)
    if is_m4a(p):
        current = MP4(p).tags
        if current and current.get("covr") and not replace:
            return False

        def edit(tmp: Path) -> None:
            audio = _load_mp4(tmp)
            audio.tags["covr"] = [MP4Cover(jpeg, imageformat=MP4Cover.FORMAT_JPEG)]
            audio.save()
        _edit_atomic(p, edit)
        return True
    tags = _load(p)
    if tags.getall("APIC") and not replace:
        return False
    tags.delall("APIC")
    tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=jpeg))
    _edit_atomic(p, _save_id3(tags))
    return True


def write_cover_jpg(folder, jpeg: bytes, protected: list[Path], replace: bool = False) -> bool:
    target = guard(Path(folder) / "cover.jpg", protected)
    if target.exists() and not replace:
        return False
    atomic_write_bytes(target, jpeg)
    return True
