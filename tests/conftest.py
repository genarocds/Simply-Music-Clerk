"""Genera MP3 sintéticos válidos (sin ffmpeg) para que las pruebas corran igual en Termux."""
from pathlib import Path

import pytest
from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, TRCK

_BITRATE_IDX = {128: 9, 192: 11, 320: 14}


def make_mp3(path: Path, seconds: float = 3, kbps: int = 128, seed: int = 1, **tags) -> Path:
    """MPEG-1 Layer III, 44.1 kHz, CBR. `seed` cambia el contenido del audio."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header = bytes([0xFF, 0xFB, (_BITRATE_IDX[kbps] << 4), 0xC4])
    frame = header + bytes([seed % 256]) * (144 * kbps * 1000 // 44100 - 4)
    path.write_bytes(frame * int(seconds * 44100 / 1152))
    if tags:
        id3 = ID3()
        for cls, k in ((TIT2, "title"), (TPE1, "artist"), (TALB, "album"), (TRCK, "track")):
            if k in tags:
                id3.add(cls(encoding=3, text=str(tags[k])))
        if tags.get("cover"):
            id3.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=b"\xff\xd8fake"))
        id3.save(path)
    return path


@pytest.fixture
def mp3():
    return make_mp3


@pytest.fixture
def m4a():
    """M4A (AAC) sintético, sin etiquetas, como los que el usuario tiene en el teléfono."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from synthetic_audio import write_audio
    return write_audio
