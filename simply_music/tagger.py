"""Escritura de etiquetas ID3 y carátula APIC.

Solo se usa sobre COPIAS en output_dir (Fase 4). Cada función recibe las carpetas protegidas
y se niega a tocar cualquier archivo dentro de ellas: input_dir es de solo lectura para la app."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, ID3NoHeaderError

from .cache import atomic_write_bytes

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


def _save_atomic(tags: ID3, path: Path) -> None:
    """mutagen reescribe el archivo en su sitio; si se corta a mitad, el MP3 queda dañado.
    Se edita una copia temporal y se cambia de golpe."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".tmp")
    os.close(fd)
    try:
        shutil.copy2(path, tmp)
        tags.save(tmp, v2_version=3)   # ID3v2.3: lo leen todos los reproductores de Android; tildes en UTF-16
        with open(tmp, "r+b") as f:    # a disco antes del cambio: si se va la batería, no queda un MP3 vacío
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def apply_tags(path, changes: dict[str, list], protected: list[Path]) -> None:
    """changes = {"album": [viejo, nuevo], ...} tal como lo propone el enriquecedor."""
    p = guard(path, protected)
    tags = _load(p)
    for field, (_old, new) in changes.items():
        frame = FRAMES[field]
        tags.setall(frame.__name__, [frame(encoding=3, text=[str(new)])])
    _save_atomic(tags, p)


def embed_cover(path, jpeg: bytes, protected: list[Path], replace: bool = False) -> bool:
    """Devuelve False si ya había carátula y no se autorizó reemplazarla."""
    p = guard(path, protected)
    tags = _load(p)
    if tags.getall("APIC") and not replace:
        return False
    tags.delall("APIC")
    tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=jpeg))
    _save_atomic(tags, p)
    return True


def write_cover_jpg(folder, jpeg: bytes, protected: list[Path], replace: bool = False) -> bool:
    target = guard(Path(folder) / "cover.jpg", protected)
    if target.exists() and not replace:
        return False
    atomic_write_bytes(target, jpeg)
    return True
