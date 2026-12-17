"""Cliente HTTP con User-Agent, timeouts, reintentos, límite de ritmo por servidor y modo sin conexión."""
from __future__ import annotations

import time
from urllib.parse import urlsplit

import requests

from . import __version__
from .config import require_contact

RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_S = 30


class OfflineError(RuntimeError):
    """Se pidió internet estando en modo sin conexión."""


class HttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class HttpClient:
    def __init__(self, user_agent: str, timeout_s: float = 10, retries: int = 2,
                 backoff_s: float = 1.0, rate_limits_s: dict[str, float] | None = None,
                 offline: bool = False, session=None, sleep=time.sleep, clock=time.monotonic):
        self.user_agent = user_agent
        self.timeout_s = timeout_s
        self.retries = retries
        self.backoff_s = backoff_s
        self.rate_limits_s = rate_limits_s or {}
        self.offline = offline
        self.session = session or requests.Session()
        self.sleep, self.clock = sleep, clock
        self._last: dict[str, float] = {}

    @classmethod
    def from_config(cls, cfg: dict, **kw) -> "HttpClient":
        n = cfg["network"]
        ua = "SimplyMusicClerk/{} ( {} )".format(
            __version__, "offline" if n["offline"] else require_contact(cfg))
        return cls(ua, n["timeout_s"], n["retries"], n["backoff_s"], n["rate_limits_s"],
                   n["offline"], **kw)

    def _interval(self, host: str) -> float:
        return max((s for h, s in self.rate_limits_s.items()
                    if host == h or host.endswith("." + h)), default=0.0)

    def _wait_turn(self, host: str) -> None:
        interval = self._interval(host)
        if interval and host in self._last:
            wait = interval - (self.clock() - self._last[host])
            if wait > 0:
                self.sleep(wait)
        self._last[host] = self.clock()

    def _request(self, url: str, params: dict | None = None, stream: bool = False):
        if self.offline:
            raise OfflineError(url)
        host = urlsplit(url).hostname or ""
        last: HttpError | None = None
        for attempt in range(self.retries + 1):
            self._wait_turn(host)
            delay = self.backoff_s * 2 ** attempt
            try:
                r = self.session.get(url, params=params, timeout=self.timeout_s, stream=stream,
                                     headers={"User-Agent": self.user_agent})
            except (requests.Timeout, requests.ConnectionError) as e:
                last = HttpError(f"{type(e).__name__}: {e}")   # transitorio: se reintenta
            except requests.RequestException as e:
                raise HttpError(f"{type(e).__name__}: {e}") from e   # URL mala, bucle de redirección...
            else:
                if r.status_code == 200:
                    return r
                last = HttpError(f"HTTP {r.status_code} en {url}", r.status_code)
                retry_after = str(r.headers.get("Retry-After", ""))
                r.close()
                if r.status_code not in RETRY_STATUS:
                    raise last
                if retry_after.isdigit():
                    delay = min(int(retry_after), MAX_RETRY_AFTER_S)
            if attempt < self.retries:
                self.sleep(delay)
        raise last

    def get_json(self, url: str, params: dict | None = None):
        r = self._request(url, params)
        try:
            return r.json()
        except ValueError as e:
            raise HttpError(f"respuesta no es JSON válido: {url}") from e

    def get_bytes(self, url: str, max_bytes: int) -> bytes:
        r = self._request(url, stream=True)
        try:
            size = r.headers.get("Content-Length")
            if size and size.isdigit() and int(size) > max_bytes:
                raise HttpError(f"archivo demasiado grande ({size} bytes)")
            data = bytearray()
            for chunk in r.iter_content(64 * 1024):
                data += chunk
                if len(data) > max_bytes:
                    raise HttpError(f"archivo demasiado grande (> {max_bytes} bytes)")
            return bytes(data)
        except requests.RequestException as e:
            raise HttpError(f"descarga interrumpida: {type(e).__name__}: {e}") from e
        finally:
            r.close()
