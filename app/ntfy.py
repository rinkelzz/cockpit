"""ntfy: Topics abonnieren und Nachrichten im Cockpit speichern.

Pro aktivem Topic hält ein Hintergrund-Thread eine Streaming-Verbindung zu
<server>/<topic>/json offen. ntfy schickt jede Nachricht als eine JSON-Zeile, dazwischen
alle ~45 s ein „keepalive“. Nach einem Neustart oder Verbindungsabbruch holt der Thread
alles Verpasste mit ?since=<letzte Nachricht> nach (ntfy.sh hebt Nachrichten ~12 Stunden auf).

Topic-Name und Zugangsdaten liegen in der Tabelle secrets (nie in Sicherungen).
"""
import base64
import json
import re
import sqlite3
import threading
import time
import urllib.parse
from typing import Dict, Optional, Tuple

from . import secretstore
from .db import connect, get_setting
from .timeutil import now_utc_str
from .webclient import WebError, check_url, open_url

TOPIC_RE = re.compile(r"^[-_A-Za-z0-9]{1,64}$")
STREAM_TIMEOUT = 100      # Sekunden ohne Daten (ntfy schickt alle 45 s ein keepalive)
MAX_BACKOFF = 300
AUTH_KINDS = ("none", "token", "basic")


# --- Konfiguration -----------------------------------------------------------

def topic_secret_keys(topic_id: int) -> Tuple[str, str]:
    return f"ntfy_topic:{topic_id}", f"ntfy_secret:{topic_id}"


def topic_config(conn: sqlite3.Connection, row: sqlite3.Row) -> Dict:
    k_topic, k_secret = topic_secret_keys(row["id"])
    return {"id": row["id"], "user_id": row["user_id"], "server": row["server"], "topic": secretstore.get(conn, k_topic),
            "auth": row["auth"], "auth_user": row["auth_user"], "secret": secretstore.get(conn, k_secret),
            "last_msg_id": row["last_msg_id"]}


def base_url(cfg: Dict) -> str:
    return cfg["server"].rstrip("/") + "/" + urllib.parse.quote(cfg["topic"], safe="")


def auth_headers(cfg: Dict) -> Dict:
    if cfg["auth"] == "token" and cfg["secret"]:
        return {"Authorization": "Bearer " + cfg["secret"]}
    if cfg["auth"] == "basic" and cfg["auth_user"]:
        raw = (cfg["auth_user"] + ":" + (cfg["secret"] or "")).encode("utf-8")
        return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}
    return {}


def check_topic(topic: str) -> str:
    topic = (topic or "").strip()
    # „ntfy.sh/mein-topic“ oder die ganze Adresse aus der App eingefügt → nur den Topic-Teil nehmen
    if "/" in topic:
        topic = topic.rstrip("/").rsplit("/", 1)[-1]
    if not TOPIC_RE.match(topic):
        raise ValueError("Topic-Name: nur Buchstaben, Ziffern, - und _ (höchstens 64 Zeichen)")
    return topic


def guessable(topic: str) -> bool:
    """Kurze oder leicht zu erratende Namen – auf öffentlichen Servern kann jeder mitlesen, der den Namen kennt."""
    return len(topic) < 12 or not re.search(r"\d", topic)


# --- Nachrichten speichern ---------------------------------------------------

def _text(v, limit: int) -> str:
    return str(v or "")[:limit]


def store_event(conn: sqlite3.Connection, topic_id: int, ev: Dict) -> bool:
    """Eine Zeile aus dem ntfy-Stream verarbeiten. True = neue Nachricht gespeichert."""
    if not isinstance(ev, dict) or ev.get("event") != "message" or not ev.get("id"):
        return False
    try:
        prio = int(ev.get("priority") or 3)
    except (TypeError, ValueError):
        prio = 3
    prio = min(5, max(1, prio))
    tags = [str(t)[:40] for t in (ev.get("tags") or []) if isinstance(t, (str, int))][:10]
    att = ev.get("attachment") if isinstance(ev.get("attachment"), dict) else {}
    click = _text(ev.get("click"), 1000)
    if click and not re.match(r"^https?://", click, re.I):
        click = ""  # nur echte Links (kein javascript: o. Ä.)
    attach_url = _text(att.get("url"), 1000)
    if attach_url and not re.match(r"^https?://", attach_url, re.I):
        attach_url = ""
    try:
        ts = int(ev.get("time") or time.time())
    except (TypeError, ValueError):
        ts = int(time.time())
    cur = conn.execute(
        "INSERT OR IGNORE INTO ntfy_messages(topic_id, msg_id, ts, title, message, priority, tags, click, attach_url, "
        "attach_name, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (topic_id, _text(ev["id"], 64), ts, _text(ev.get("title"), 300), _text(ev.get("message"), 8000), prio,
         json.dumps(tags), click, attach_url, _text(att.get("name"), 200), now_utc_str()))
    conn.execute("UPDATE ntfy_topics SET last_msg_id = ? WHERE id = ?", (_text(ev["id"], 64), topic_id))
    return cur.rowcount > 0


def set_status(conn: sqlite3.Connection, topic_id: int, status: str) -> None:
    conn.execute("UPDATE ntfy_topics SET status = ?, status_at = ? WHERE id = ?", (status[:300], now_utc_str(), topic_id))


def prune(conn: sqlite3.Connection) -> int:
    """Nachrichten älter als ntfy_keep_days Tage löschen und pro Topic nur die neuesten n behalten."""
    keep = int(get_setting(conn, "ntfy_keep") or 2000)
    days = int(get_setting(conn, "ntfy_keep_days") or 0)
    n = 0
    if days > 0:
        n += conn.execute("DELETE FROM ntfy_messages WHERE ts < ?", (int(time.time()) - days * 86400,)).rowcount
    for (tid,) in conn.execute("SELECT id FROM ntfy_topics").fetchall():
        cur = conn.execute("DELETE FROM ntfy_messages WHERE topic_id = ? AND id NOT IN "
                           "(SELECT id FROM ntfy_messages WHERE topic_id = ? ORDER BY ts DESC, id DESC LIMIT ?)",
                           (tid, tid, keep))
        n += cur.rowcount
    return n


# --- Abrufen -----------------------------------------------------------------

def _since(cfg: Dict) -> str:
    return cfg.get("last_msg_id") or "all"


def poll(conn: sqlite3.Connection, topic_id: int) -> int:
    """Einmal abholen, was ntfy noch zwischengespeichert hat (ohne offene Verbindung). Liefert neue Nachrichten."""
    row = conn.execute("SELECT * FROM ntfy_topics WHERE id = ?", (topic_id,)).fetchone()
    if not row:
        return 0
    cfg = topic_config(conn, row)
    if not cfg["topic"]:
        raise WebError("Topic-Name fehlt – bitte unter Verbindungen neu eintragen")
    url = base_url(cfg) + "/json?poll=1&since=" + urllib.parse.quote(_since(cfg))
    new = 0
    with open_url(url, headers=auth_headers(cfg), timeout=30) as r:
        for raw in r:
            try:
                ev = json.loads(raw.decode("utf-8"))
            except ValueError:
                continue
            if store_event(conn, topic_id, ev):
                new += 1
    set_status(conn, topic_id, "verbunden")
    return new


def send_test(conn: sqlite3.Connection, topic_id: int, who: str) -> None:
    row = conn.execute("SELECT * FROM ntfy_topics WHERE id = ?", (topic_id,)).fetchone()
    cfg = topic_config(conn, row)
    headers = auth_headers(cfg)
    headers.update({"Title": "Cockpit-Test", "Tags": "white_check_mark", "Content-Type": "text/plain; charset=utf-8"})
    body = f"Testnachricht aus dem Cockpit von {who} – wenn du das liest, klappt die Verbindung.".encode("utf-8")
    with open_url(base_url(cfg), method="POST", headers=headers, body=body, timeout=20) as r:
        r.read()


# --- Hintergrund-Empfang -----------------------------------------------------

class _Listener(threading.Thread):
    def __init__(self, cfg: Dict):
        super().__init__(name=f"cockpit-ntfy-{cfg['id']}", daemon=True)
        self.cfg = cfg
        self.stop_event = threading.Event()

    def run(self) -> None:
        backoff = 5
        while not self.stop_event.is_set():
            try:
                self._stream()
                backoff = 5  # Verbindung lief und wurde normal beendet → gleich neu verbinden
            except WebError as e:
                self._status(f"Fehler: {e}")
                if e.status in (401, 403):
                    backoff = MAX_BACKOFF  # falsche Zugangsdaten: nicht dauernd anklopfen
            except Exception as e:  # noqa: BLE001 – der Thread darf nie sterben
                self._status(f"Fehler: {type(e).__name__}: {e}")
            if self.stop_event.wait(backoff):
                return
            backoff = min(MAX_BACKOFF, backoff * 2)

    def _status(self, text: str) -> None:
        if self.stop_event.is_set():
            return
        conn = connect()
        try:
            set_status(conn, self.cfg["id"], text)
        finally:
            conn.close()

    def _stream(self) -> None:
        conn = connect()
        try:
            row = conn.execute("SELECT last_msg_id FROM ntfy_topics WHERE id = ?", (self.cfg["id"],)).fetchone()
            if not row:
                self.stop_event.set()
                return
            since = row["last_msg_id"] or "all"
        finally:
            conn.close()
        url = base_url(self.cfg) + "/json?since=" + urllib.parse.quote(since)
        with open_url(url, headers=auth_headers(self.cfg), timeout=STREAM_TIMEOUT) as r:
            self._status("verbunden")
            for raw in r:
                if self.stop_event.is_set():
                    return
                try:
                    ev = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if ev.get("event") != "message":
                    continue
                conn = connect()
                try:
                    store_event(conn, self.cfg["id"], ev)
                finally:
                    conn.close()


_lock = threading.Lock()
_listeners: Dict[int, Tuple[tuple, _Listener]] = {}


def _signature(cfg: Dict) -> tuple:
    return (cfg["server"], cfg["topic"], cfg["auth"], cfg["auth_user"], cfg["secret"])


def sync_listeners() -> None:
    """Threads an die aktiven Topics anpassen (neue starten, geänderte neu verbinden, gelöschte stoppen)."""
    conn = connect()
    try:
        rows = conn.execute("SELECT t.* FROM ntfy_topics t JOIN users u ON u.id = t.user_id "
                            "WHERE t.active = 1 AND t.send_only = 0 AND u.active = 1").fetchall()
        wanted = {}
        for row in rows:
            cfg = topic_config(conn, row)
            if cfg["topic"]:
                wanted[row["id"]] = cfg
    finally:
        conn.close()
    with _lock:
        for tid in list(_listeners):
            sig, th = _listeners[tid]
            if tid not in wanted or _signature(wanted[tid]) != sig or not th.is_alive():
                th.stop_event.set()
                del _listeners[tid]
        for tid, cfg in wanted.items():
            if tid not in _listeners:
                th = _Listener(cfg)
                _listeners[tid] = (_signature(cfg), th)
                th.start()


def stop_all() -> None:
    with _lock:
        for _sig, th in _listeners.values():
            th.stop_event.set()
        _listeners.clear()


def listener_count() -> int:
    with _lock:
        return sum(1 for _s, th in _listeners.values() if th.is_alive())


_enabled = False


def enable() -> None:
    """Beim App-Start (nicht in Tests): ab jetzt laufen die Hintergrund-Verbindungen."""
    global _enabled
    _enabled = True
    sync_listeners()


def changed() -> None:
    """Nach Änderungen an Topics aufrufen."""
    if _enabled:
        threading.Thread(target=sync_listeners, daemon=True).start()


def row_out(conn: sqlite3.Connection, row: sqlite3.Row, unread: Optional[int] = None) -> Dict:
    k_topic, k_secret = topic_secret_keys(row["id"])
    topic = secretstore.get(conn, k_topic)
    if unread is None:
        unread = conn.execute("SELECT COUNT(*) FROM ntfy_messages WHERE topic_id = ? AND is_read = 0", (row["id"],)).fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM ntfy_messages WHERE topic_id = ?", (row["id"],)).fetchone()[0]
    return {"id": row["id"], "server": row["server"], "name": row["name"], "color": row["color"], "auth": row["auth"],
            "auth_user": row["auth_user"], "active": bool(row["active"]), "status": row["status"], "status_at": row["status_at"],
            "topic_masked": secretstore.masked(topic), "topic_set": bool(topic), "secret_set": bool(secretstore.get(conn, k_secret)),
            "public_server": row["server"].rstrip("/").lower() in ("https://ntfy.sh", "http://ntfy.sh"),
            "guessable": bool(topic) and guessable(topic), "unread": unread, "total": total,
            "send_only": bool(row["send_only"])}


def server_url(value: str) -> str:
    return check_url(value or "https://ntfy.sh")
