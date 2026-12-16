"""Detección de duplicados exactos (hash del audio) y similares (artista+título+duración)."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .models import Track
from .normalize import key, title_key


@dataclass
class DuplicateGroup:
    keeper: Track
    duplicates: list[Track] = field(default_factory=list)
    reason: str = ""          # "exact" | "similar"


def _rank(t: Track, priority: list[str]) -> tuple:
    parts = {
        "bitrate": -t.bitrate_kbps,                # mayor bitrate primero
        "size": -t.size_bytes,                     # luego mayor tamaño
        "mtime": t.mtime,                          # luego el más antiguo (el original)
        "path": (len(str(t.path)), str(t.path)),   # luego la ruta más corta
    }
    return tuple(parts[p] for p in priority)


def _group(tracks: list[Track], priority: list[str], reason: str) -> DuplicateGroup:
    keeper = min(tracks, key=lambda t: _rank(t, priority))
    return DuplicateGroup(keeper, [t for t in tracks if t is not keeper], reason)


def find_duplicates(tracks: list[Track], cfg: dict) -> list[DuplicateGroup]:
    d = cfg["duplicates"]
    priority = d["keep_priority"]
    unknown = cfg["layout"]["unknown_artist"]
    groups: list[DuplicateGroup] = []
    already_dup: set[int] = set()

    if d["exact"]:
        by_hash: dict[str, list[Track]] = defaultdict(list)
        for t in tracks:
            if t.audio_hash:
                by_hash[t.audio_hash].append(t)
        for same in by_hash.values():
            if len(same) > 1:
                g = _group(same, priority, "exact")
                groups.append(g)
                already_dup.update(id(t) for t in g.duplicates)

    if d["similar"]:
        tol = d["duration_tolerance_s"]
        by_name: dict[tuple[str, str], list[Track]] = defaultdict(list)
        for t in tracks:
            # Sin artista real o sin duración no hay base segura para llamarlo duplicado.
            if id(t) in already_dup or t.norm_artist in (None, unknown) or not t.duration_s:
                continue
            tk = title_key(t.norm_title)
            if tk:
                by_name[(key(t.norm_artist), tk)].append(t)
        for same in by_name.values():
            same.sort(key=lambda t: t.duration_s)
            cluster = [same[0]]
            for t in same[1:]:
                if t.duration_s - cluster[0].duration_s <= tol:
                    cluster.append(t)
                else:
                    if len(cluster) > 1:
                        groups.append(_group(cluster, priority, "similar"))
                    cluster = [t]
            if len(cluster) > 1:
                groups.append(_group(cluster, priority, "similar"))

    return groups
