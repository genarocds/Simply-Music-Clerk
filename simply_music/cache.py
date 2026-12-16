"""Caché JSON local con caducidad. Escritura atómica para no corromperla si se corta la app."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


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
        if not isinstance(entry, dict) or "t" not in entry:
            return False, None
        if not allow_expired and self.clock() - entry["t"] > self.ttl_s:
            return False, None
        return True, entry.get("v")

    def set(self, key: str, value: Any) -> None:
        self.data[key] = {"t": self.clock(), "v": value}
        self.dirty = True

    def save(self) -> None:
        if not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
        self.dirty = False
