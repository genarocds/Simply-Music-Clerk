"""Modelo de datos: una pista escaneada y las acciones planeadas sobre ella."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path


@dataclass
class Track:
    path: Path
    # Etiquetas ID3 (None = falta)
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    album_artist: str | None = None
    year: str | None = None
    track_no: int | None = None
    genre: str | None = None
    has_cover: bool = False
    # Datos técnicos
    bitrate_kbps: int = 0
    duration_s: float = 0.0
    size_bytes: int = 0
    mtime: float = 0.0
    audio_hash: str | None = None   # SHA-256 del audio sin etiquetas
    # Rellenado por el normalizador
    norm_artist: str | None = None
    norm_title: str | None = None

    @property
    def missing(self) -> list[str]:
        """Campos que el enriquecedor (Fase 3) debe intentar completar."""
        fields = ("title", "artist", "album", "album_artist", "year", "track_no", "genre")
        out = [f for f in fields if getattr(self, f) in (None, "")]
        return out + ([] if self.has_cover else ["cover"])


class ActionType(str, Enum):
    COPY = "copy"              # input -> output (organizar)
    QUARANTINE = "quarantine"  # duplicado -> _duplicates_quarantine
    TAG = "tag"                # escribir etiquetas
    COVER = "cover"            # incrustar carátula
    SKIP = "skip"


@dataclass
class Action:
    type: ActionType
    source: Path
    target: Path | None = None
    reason: str = ""
    changes: dict = field(default_factory=dict)   # {"artist": ["viejo", "nuevo"], ...}

    def to_log(self) -> dict:
        d = asdict(self)
        d["type"] = self.type.value
        d["source"] = str(self.source)
        d["target"] = str(self.target) if self.target else None
        return d


@dataclass
class Plan:
    """Todo lo que se haría. En dry-run solo se reporta; con --apply se ejecuta."""
    actions: list[Action] = field(default_factory=list)

    def add(self, action: Action) -> None:
        self.actions.append(action)

    def summary(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for a in self.actions:
            out[a.type.value] = out.get(a.type.value, 0) + 1
        return out
