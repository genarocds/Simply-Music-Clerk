"""Caché JSON local con caducidad. Escritura atómica para no corromperla si se corta la app."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


def _umask() -> int:
    current = os.umask(0)
    os.umask(current)
    return current


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    """Escribe en un temporal del mismo directorio y lo cambia de golpe: si la app se corta
    (Android mata Termux, se va la batería) queda el archivo viejo o el nuevo, nunca uno a medias."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".", suffix=".tmp")
    try:
        os.chmod(tmp, 0o666 & ~_umask())   # mkstemp crea 0600; el archivo final lleva permisos normales
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class JsonCache:
    def __init__(self, path: str | Path, ttl_s: float, clock=time.time):
        self.path = Path(path)
        self.ttl_s = ttl_s
        self.clock = clock
        self.dirty = False
        try:
            self.data: dict = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(self.data, dict):
                self.data = {}
        except FileNotFoundError:
            self.data = {}
        except (ValueError, OSError):
            self.data = {}   # caché dañada: se reconstruye sola, nunca detiene la app

    def get(self, key: str, allow_expired: bool = False) -> tuple[bool, Any]:
        """(encontrado, valor). Distingue 'no está' de 'está guardado como lista vacía'."""
        entry = self.data.get(key)
        if not isinstance(entry, dict) or not isinstance(entry.get("t"), (int, float)):
            return False, None   # entrada dañada o editada a mano: se trata como si no existiera
        if not allow_expired and self.clock() - entry["t"] > self.ttl_s:
            return False, None
        return True, entry.get("v")

    def set(self, key: str, value: Any) -> None:
        self.data[key] = {"t": self.clock(), "v": value}
        self.dirty = True

    def save(self) -> None:
        if not self.dirty:
            return
        atomic_write_bytes(self.path, json.dumps(self.data, ensure_ascii=False).encode("utf-8"))
        self.dirty = False
