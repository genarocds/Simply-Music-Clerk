"""Dobles de prueba: ninguna prueba toca internet."""
import io
import json

import requests
from PIL import Image


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.closed = False

    def json(self):
        return json.loads(self._body)

    def iter_content(self, size):
        for i in range(0, len(self._body), size):
            yield self._body[i:i + size]

    def close(self):
        self.closed = True


class FakeSession:
    """routes: {fragmento_de_url: respuesta | excepción | lista de ellas (una por llamada)}"""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, params=None, timeout=None, stream=False, headers=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout, "headers": headers})
        for frag, resp in self.routes.items():
            if frag in url:
                if isinstance(resp, list):
                    resp = resp.pop(0) if len(resp) > 1 else resp[0]
                if isinstance(resp, Exception):
                    raise resp
                return resp
        return FakeResponse(404)


def image_bytes(w=1200, h=1200, fmt="JPEG", mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, (w, h), (200, 30, 30) if mode == "RGB" else None).save(buf, fmt)
    return buf.getvalue()


def itunes_result(title, artist, album, ms, year="2022", track=1, genre="Música Urbana", collection_artist=None):
    r = {"wrapperType": "track", "kind": "song", "trackId": 1, "trackName": title, "artistName": artist,
         "collectionName": album, "releaseDate": f"{year}-05-06T07:00:00Z", "trackNumber": track,
         "primaryGenreName": genre, "trackTimeMillis": ms,
         "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/x/100x100bb.jpg"}
    if collection_artist:
        r["collectionArtistName"] = collection_artist
    return r


def mb_recording(title, artist_credit, length_ms, releases, rid="rec-1"):
    return {"id": rid, "title": title, "length": length_ms,
            "artist-credit": artist_credit, "releases": releases}


TIMEOUT = requests.Timeout("read timed out")
