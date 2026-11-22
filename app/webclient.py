"""Kleiner HTTP-Client für ntfy und GitHub – nur Standardbibliothek.

- folgt keinen Weiterleitungen (sonst könnte ein Server Zugangsdaten an eine andere Adresse umleiten)
- nur http/https, keine Ziele auf der NAS selbst (127.0.0.1, ::1, localhost)
"""
import ipaddress
import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Optional, Tuple

from . import __version__

USER_AGENT = f"cockpit/{__version__}"


class WebError(Exception):
    def __init__(self, message: str, status: int = 0, headers: Optional[Dict] = None):
        super().__init__(message)
        self.status = status
        self.headers = headers or {}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def check_url(url: str) -> str:
    """Adresse prüfen und normalisieren (ohne / am Ende). Wirft ValueError mit verständlicher Meldung."""
    url = (url or "").strip().rstrip("/")
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Adresse muss mit http:// oder https:// beginnen")
    if p.username or p.password:
        raise ValueError("Zugangsdaten bitte nicht in die Adresse schreiben, sondern unter „Anmeldung“")
    if p.query or p.fragment:
        raise ValueError("Adresse ohne ? und #")
    host = p.hostname.lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError("Ziele auf der NAS selbst sind nicht erlaubt – bitte die LAN-Adresse verwenden")
    try:
        if ipaddress.ip_address(host).is_loopback:
            raise ValueError("Ziele auf der NAS selbst sind nicht erlaubt – bitte die LAN-Adresse verwenden")
    except ValueError as e:
        if "NAS selbst" in str(e):
            raise
    return url


def open_url(url: str, method: str = "GET", headers: Optional[Dict] = None, body: Optional[bytes] = None,
             timeout: float = 20):
    """Anfrage senden, Antwortobjekt zurück (mit with … benutzen). HTTP-Fehler → WebError."""
    h = {"User-Agent": USER_AGENT}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, method=method, headers=h)
    try:
        return _opener.open(req, timeout=timeout)  # noqa: S310 – Adresse vorher mit check_url geprüft
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            raw = e.read(4000).decode("utf-8", "replace")
            try:
                data = json.loads(raw)
                detail = data.get("message") or data.get("error") or ""
            except ValueError:
                detail = raw.strip()[:200]
        except OSError:
            pass
        hdrs = {k.lower(): v for k, v in (e.headers or {}).items()}
        if 300 <= e.code < 400:
            raise WebError(f"Server leitet weiter ({e.code}) – bitte die endgültige Adresse eintragen", e.code, hdrs)
        raise WebError(f"HTTP {e.code}" + (f": {detail}" if detail else ""), e.code, hdrs)
    except (urllib.error.URLError, socket.timeout, OSError) as e:
        reason = getattr(e, "reason", e)
        raise WebError(f"nicht erreichbar ({reason})")


def request_json(url: str, method: str = "GET", headers: Optional[Dict] = None, payload=None,
                 timeout: float = 20) -> Tuple[int, Dict, object]:
    """JSON-Anfrage. Liefert (Status, Header klein geschrieben, Daten). 304 liefert Daten None."""
    h = dict(headers or {})
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        h["Content-Type"] = "application/json"
    try:
        with open_url(url, method, h, body, timeout) as r:
            raw = r.read()
            hdrs = {k.lower(): v for k, v in r.headers.items()}
            data = json.loads(raw.decode("utf-8")) if raw else None
            return r.status, hdrs, data
    except WebError as e:
        if e.status == 304:
            return 304, e.headers, None
        raise
    except ValueError:
        raise WebError("Antwort ist kein gültiges JSON")
