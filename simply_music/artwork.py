"""Descarga, valida y prepara carátulas: JPEG, cuadradas, máximo max_px × max_px."""
from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from .cache import atomic_write_bytes
from .http import HttpClient

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_ASPECT = 1.25   # más alargada que esto no es una portada de álbum
# Un archivo pequeño puede declarar dimensiones enormes ("bomba de descompresión").
# 4096×4096 en RGB son ~50 MB al decodificar: aguantable en un teléfono. Se revisa ANTES de decodificar.
MAX_SOURCE_PIXELS = 4096 * 4096


class ArtworkError(ValueError):
    pass


@dataclass
class Artwork:
    path: Path
    width: int
    height: int
    sha256: str
    source_url: str


def prepare_image(raw: bytes, max_px: int, min_px: int) -> tuple[bytes, int, int]:
    """Valida el contenido real (no la extensión ni el Content-Type) y devuelve JPEG listo para APIC."""
    if not raw:
        raise ArtworkError("imagen vacía")
    try:
        with warnings.catch_warnings():       # el límite lo pone MAX_SOURCE_PIXELS, no el aviso de Pillow
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(raw))  # solo lee la cabecera, todavía no decodifica
        w, h = src_size = im.size
        fmt = im.format
        if fmt not in ALLOWED_FORMATS:
            raise ArtworkError(f"formato no admitido: {fmt}")
        if w * h > MAX_SOURCE_PIXELS:
            raise ArtworkError(f"imagen demasiado grande para decodificar ({w}x{h})")
        im.verify()
        im = Image.open(io.BytesIO(raw))
        if fmt == "JPEG":
            im.draft("RGB", (max_px, max_px))  # JPEG grande: decodifica ya reducido, ahorra memoria
        im.load()
    except ArtworkError:
        raise
    except Image.DecompressionBombError as e:
        raise ArtworkError(f"imagen demasiado grande para decodificar: {e}") from e
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as e:
        raise ArtworkError(f"no es una imagen válida: {e}") from e
    if min(w, h) < min_px:
        raise ArtworkError(f"imagen demasiado pequeña ({w}x{h}, mínimo {min_px})")
    if max(w, h) / min(w, h) > MAX_ASPECT:
        raise ArtworkError(f"imagen no es cuadrada ({w}x{h})")
    if fmt == "JPEG" and im.size == src_size and max(w, h) <= max_px and im.mode in ("RGB", "L"):
        return raw, w, h   # ya sirve: no se recomprime
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        im = Image.new("RGB", rgba.size, (255, 255, 255))
        im.paste(rgba, mask=rgba.split()[-1])   # transparencia sobre fondo blanco
    else:
        im = im.convert("RGB")
    im.thumbnail((max_px, max_px), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue(), im.width, im.height


class ArtworkFetcher:
    """Las carátulas se guardan en la caché (nunca en input_dir) y se reutilizan entre pistas del mismo álbum."""

    def __init__(self, http: HttpClient, cache_dir: Path, max_px: int = 1000,
                 min_px: int = 300, max_bytes: int = 10_000_000):
        self.http = http
        self.dir = Path(cache_dir) / "artwork"
        self.max_px, self.min_px, self.max_bytes = max_px, min_px, max_bytes

    @classmethod
    def from_config(cls, cfg: dict, http: HttpClient) -> "ArtworkFetcher":
        a = cfg["artwork"]
        return cls(http, cfg["cache"]["dir"], a["max_px"], a["min_px"], a["max_bytes"])

    def get(self, url: str) -> Artwork:
        path = self.dir / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".jpg")
        if path.exists():
            try:
                data, w, h = prepare_image(path.read_bytes(), self.max_px, self.min_px)
                return Artwork(path, w, h, hashlib.sha256(data).hexdigest(), url)
            except ArtworkError:
                path.unlink(missing_ok=True)   # caché dañada: se vuelve a bajar
        data, w, h = prepare_image(self.http.get_bytes(url, self.max_bytes), self.max_px, self.min_px)
        atomic_write_bytes(path, data)
        return Artwork(path, w, h, hashlib.sha256(data).hexdigest(), url)
