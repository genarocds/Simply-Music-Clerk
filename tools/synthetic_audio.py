"""Archivos de audio SINTÉTICOS para pruebas: MP3 y M4A válidos para mutagen, sin ffmpeg.

El contenido es relleno (no se oye nada útil); lo que importa es que la estructura, la duración,
el bitrate y las etiquetas sean reales, igual que en un archivo de verdad."""
from __future__ import annotations

import struct
from pathlib import Path

_BITRATE_IDX = {64: 5, 128: 9, 192: 11, 320: 14}


def mp3_bytes(seconds: float, kbps: int, seed: int) -> bytes:
    """MPEG-1 Layer III, 44.1 kHz, CBR. `seed` cambia el contenido del audio."""
    header = bytes([0xFF, 0xFB, _BITRATE_IDX[kbps] << 4, 0xC4])
    frame = header + bytes([seed % 256]) * (144 * kbps * 1000 // 44100 - 4)
    return frame * int(seconds * 44100 / 1152)


def _box(kind: bytes, *parts: bytes) -> bytes:
    payload = b"".join(parts)
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def _full(kind: bytes, version_flags: int, *parts: bytes) -> bytes:
    return _box(kind, struct.pack(">I", version_flags), *parts)


def _descr(tag: int, payload: bytes) -> bytes:
    return bytes([tag, len(payload)]) + payload


def m4a_bytes(seconds: float, kbps: int, seed: int) -> bytes:
    """MP4/M4A con una pista AAC-LC (mp4a.40.2), 44.1 kHz estéreo. El tamaño de 'mdat' sigue al bitrate."""
    ts = 44100
    dur = int(seconds * ts)
    matrix = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    mvhd = _full(b"mvhd", 0, struct.pack(">IIII", 0, 0, ts, dur), struct.pack(">IH", 0x10000, 0x100),
                 b"\0" * 10, matrix, b"\0" * 24, struct.pack(">I", 2))
    tkhd = _full(b"tkhd", 7, struct.pack(">IIIII", 0, 0, 1, 0, dur), b"\0" * 8,
                 struct.pack(">HHHH", 0, 0, 0x100, 0), matrix, struct.pack(">II", 0, 0))
    mdhd = _full(b"mdhd", 0, struct.pack(">IIII", 0, 0, ts, dur), struct.pack(">HH", 0x55C4, 0))
    hdlr = _full(b"hdlr", 0, b"\0" * 4, b"soun", b"\0" * 12, b"\0")
    asc = bytes([0x12, 0x10])  # AudioSpecificConfig: AAC-LC, 44.1 kHz, 2 canales
    dec = _descr(4, bytes([0x40, 0x15]) + b"\0\0\0" + struct.pack(">II", kbps * 1000, kbps * 1000)
                 + _descr(5, asc))
    esds = _full(b"esds", 0, _descr(3, struct.pack(">HB", 1, 0) + dec + _descr(6, b"\x02")))
    mp4a = _box(b"mp4a", b"\0" * 6, struct.pack(">H", 1), b"\0" * 8,
                struct.pack(">HHHHI", 2, 16, 0, 0, ts << 16), esds)
    stbl = _box(b"stbl", _full(b"stsd", 0, struct.pack(">I", 1), mp4a),
                _full(b"stts", 0, struct.pack(">I", 0)), _full(b"stsc", 0, struct.pack(">I", 0)),
                _full(b"stsz", 0, struct.pack(">II", 0, 0)), _full(b"stco", 0, struct.pack(">I", 0)))
    dinf = _box(b"dinf", _full(b"dref", 0, struct.pack(">I", 1), _full(b"url ", 1)))
    minf = _box(b"minf", _full(b"smhd", 0, b"\0" * 4), dinf, stbl)
    moov = _box(b"moov", mvhd, _box(b"trak", tkhd, _box(b"mdia", mdhd, hdlr, minf)))
    ftyp = _box(b"ftyp", b"M4A ", struct.pack(">I", 0), b"M4A mp42isom")
    mdat = _box(b"mdat", bytes([seed % 256]) * max(16, int(seconds * kbps * 1000 / 8)))
    return ftyp + moov + mdat


def write_audio(path: Path, seconds: float = 3, kbps: int = 128, seed: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = m4a_bytes(seconds, kbps, seed) if path.suffix.lower() == ".m4a" else mp3_bytes(seconds, kbps, seed)
    path.write_bytes(data)
    return path
