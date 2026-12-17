"""Crea una biblioteca de prueba con 15 MP3 SINTÉTICOS (silencio con etiquetas), para probar la app
sin tocar tu música real. Cubre: etiquetas faltantes, carátula existente, duplicados exactos y
similares, música latina con tildes y ñ, nombres de archivo incorrectos y distintas calidades.

Uso:  python tools/make_sample_library.py [carpeta]      (por defecto ~/simply-music-muestra)

La carpeta debe no existir o estar vacía: el script nunca escribe sobre archivos que ya existen.
Las duraciones son aproximadas a las versiones de álbum, para que la búsqueda en internet funcione.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1
from PIL import Image

_BITRATE_IDX = {64: 5, 128: 9, 192: 11, 320: 14}

# (archivo, segundos, kbps, etiquetas, qué se espera)
SAMPLES = [
    ("Tití Me Preguntó.mp3", 243, 320, {"title": "Tití Me Preguntó", "artist": "Bad Bunny"},
     "matched; se queda como original (mayor calidad)"),
    ("Titi me pregunto 128.mp3", 243, 128, {"title": "Titi Me Pregunto", "artist": "bad bunny"},
     "duplicado SIMILAR de la anterior (menor bitrate) -> cuarentena"),
    ("Tití Me Preguntó (copia).mp3", 243, 320, {"title": "Tití (copia)", "artist": "BAD BUNNY"},
     "duplicado EXACTO de la primera (mismo audio, otras etiquetas) -> cuarentena"),
    ("Daddy Yankee - Gasolina.mp3", 192, 128, {},
     "sin etiquetas: artista y título salen del nombre del archivo; matched"),
    ("Despacito.mp3", 229, 192, {"title": "Despacito", "artist": "Luis Fonsi feat. Daddy Yankee"},
     "colaboración: carpeta 'Luis Fonsi'; matched"),
    ("Pedro Navaja.mp3", 441, 128, {"title": "Pedro Navaja", "artist": "Ruben Blades", "album": "Siembra", "cover": True},
     "YA TIENE carátula: no se propone carátula nueva; rellena año/pista/género"),
    ("track07.mp3", 252, 128, {"title": "Vivir Mi Vida", "artist": "Marc Anthony"},
     "nombre de archivo incorrecto, etiquetas buenas; matched"),
    ("Danza Kuduro.mp3", 199, 192, {"title": "Danza Kuduro", "artist": "Don Omar & Lucenzo"},
     "colaboración con '&': carpeta 'Don Omar'; matched"),
    ("Héctor Lavoe - El Cantante.mp3", 622, 64, {},
     "sin etiquetas, baja calidad, tildes en el nombre; matched o review"),
    ("audio_0042.mp3", 180, 128, {},
     "sin etiquetas y nombre inútil: NO debe inventar datos (no_match)"),
    ("Corazon Partio.mp3", 345, 128, {"title": "Corazon Partio", "artist": "Alejandro Sanz"},
     "título sin tildes: NO se sobrescribe (solo rellena vacíos)"),
    ("Bailando.mp3", 243, 128, {"title": "Bailando", "artist": "Enrique Iglesias feat. Descemer Bueno & Gente de Zona"},
     "colaboración múltiple: carpeta 'Enrique Iglesias'"),
    ("Canción de Prueba Ñandú.mp3", 200, 128, {"title": "Canción de Prueba Ñandú", "artist": "Artista Ficticio Ñ"},
     "canción inventada: NO debe coincidir con nada (no_match)"),
    ("Tití Me Preguntó (En Vivo).mp3", 300, 128, {"title": "Tití Me Preguntó (En Vivo)", "artist": "Bad Bunny"},
     "versión en vivo, otra duración: NO es duplicado; review o no_match"),
    ("Vivir Mi Vida (dup 64k).mp3", 252, 64, {"title": "Vivir Mi Vida", "artist": "Marc Anthony"},
     "duplicado SIMILAR de track07.mp3 (64 kbps) -> cuarentena"),
]


def _frames(seconds: float, kbps: int, seed: int) -> bytes:
    header = bytes([0xFF, 0xFB, _BITRATE_IDX[kbps] << 4, 0xC4])
    frame = header + bytes([seed % 256]) * (144 * kbps * 1000 // 44100 - 4)
    return frame * int(seconds * 44100 / 1152)


def _cover() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (500, 500), (20, 60, 120)).save(buf, "JPEG")
    return buf.getvalue()


def build(dest: Path) -> list[tuple[str, str]]:
    dest = Path(dest).expanduser()
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"{dest} ya existe y no está vacía. Elige otra carpeta.")
    dest.mkdir(parents=True, exist_ok=True)
    audio: dict[tuple[int, int], int] = {}
    for i, (name, secs, kbps, tags, _) in enumerate(SAMPLES):
        # Las dos primeras versiones de 320 kbps comparten audio: así son duplicado exacto.
        seed = audio.setdefault((secs, kbps), i + 1) if name.startswith("Tití Me Preguntó") else i + 1
        path = dest / name
        path.write_bytes(_frames(secs, kbps, seed))
        if tags:
            id3 = ID3()
            for frame, k in ((TIT2, "title"), (TPE1, "artist"), (TALB, "album")):
                if k in tags:
                    id3.add(frame(encoding=3, text=tags[k]))
            if tags.get("cover"):
                id3.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=_cover()))
            id3.save(path, v2_version=3)
    (dest / "ESPERADO.txt").write_text(
        "Resultado esperado de cada archivo:\n\n"
        + "\n".join(f"- {n}: {why}" for n, *_, why in SAMPLES) + "\n", encoding="utf-8")
    return [(n, why) for n, *_, why in SAMPLES]


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "~/simply-music-muestra").expanduser()
    build(target)
    size = sum(p.stat().st_size for p in target.iterdir()) / 1e6
    print(f"Creada en {target}: {len(SAMPLES)} MP3 ({size:.0f} MB). Mira ESPERADO.txt.")
