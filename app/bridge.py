"""Brücke GitHub → ntfy: neue Issues, PRs, Kommentare und fehlgeschlagene Actions als Push aufs Handy.

Pro Benutzer: an/aus, Ziel-Topic, welche Ereignisse, eigene Aktionen ja/nein. Pro Repo abschaltbar
(gh_repos.push). Jedes Ereignis wird nur einmal gemeldet (bridge_sent). Mehr als MAX_SINGLE Ereignisse
auf einmal kommen als eine Sammelmeldung, damit das Handy nicht Sturm klingelt.

Gesendet wird per JSON an die Server-Adresse (nicht über Kopfzeilen) – so klappen Umlaute und Emojis.
"""
import json
import secrets
import sqlite3
from datetime import timedelta
from typing import Dict, List, Optional

from . import ntfy, secretstore
from .timeutil import now_utc, now_utc_str, to_utc_str
from .webclient import WebError, open_url

MAX_SINGLE = 6
FAILED = {"failure": "fehlgeschlagen", "timed_out": "Zeitüberschreitung", "startup_failure": "Startfehler"}


def config(conn: sqlite3.Connection, user_id: int) -> Dict:
    row = conn.execute("SELECT * FROM gh_bridge WHERE user_id = ?", (user_id,)).fetchone()
    if not row:
        return {"enabled": False, "topic_id": None, "ev_issues": True, "ev_comments": True, "ev_prs": True, "ev_runs": True,
                "include_own": False, "last_sent": None, "last_error": "", "sent_count": 0}
    return {"enabled": bool(row["enabled"]), "topic_id": row["topic_id"], "ev_issues": bool(row["ev_issues"]),
            "ev_comments": bool(row["ev_comments"]), "ev_prs": bool(row["ev_prs"]), "ev_runs": bool(row["ev_runs"]),
            "include_own": bool(row["include_own"]), "last_sent": row["last_sent"], "last_error": row["last_error"],
            "sent_count": row["sent_count"]}


def save(conn: sqlite3.Connection, user_id: int, **fields) -> None:
    conn.execute("INSERT OR IGNORE INTO gh_bridge(user_id) VALUES (?)", (user_id,))
    for k, v in fields.items():
        if k in ("enabled", "ev_issues", "ev_comments", "ev_prs", "ev_runs", "include_own"):
            conn.execute(f"UPDATE gh_bridge SET {k} = ? WHERE user_id = ?", (1 if v else 0, user_id))
        elif k == "topic_id":
            conn.execute("UPDATE gh_bridge SET topic_id = ? WHERE user_id = ?", (v, user_id))


def active(conn: sqlite3.Connection, user_id: int) -> bool:
    c = config(conn, user_id)
    if not (c["enabled"] and c["topic_id"]):
        return False
    return bool(conn.execute("SELECT 1 FROM ntfy_topics WHERE id = ? AND user_id = ?", (c["topic_id"], user_id)).fetchone())


def new_topic(conn: sqlite3.Connection, user_id: int, server: str = "https://ntfy.sh") -> Dict:
    """Eigenes Topic für die GitHub-Meldungen anlegen (langer Zufallsname, nur senden)."""
    server = ntfy.server_url(server)
    name = "cockpit-github-" + secrets.token_hex(8)
    cur = conn.execute("INSERT INTO ntfy_topics(user_id, server, name, color, send_only, created_at) "
                       "VALUES (?, ?, 'GitHub-Meldungen', '#8250df', 1, ?)", (user_id, server, now_utc_str()))
    tid = cur.lastrowid
    secretstore.put(conn, ntfy.topic_secret_keys(tid)[0], name)
    save(conn, user_id, topic_id=tid, enabled=True)
    return {"topic_id": tid, "topic": name, "url": server.rstrip("/") + "/" + name}


# --- Nachrichten -----------------------------------------------------------------

def _short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def render(ev: Dict) -> Dict:
    """Ereignis → ntfy-Nachricht (Titel, Text, Priorität, Tags, Link)."""
    repo = ev["repo"].split("/")[-1]
    k = ev["kind"]
    if k == "run":
        return {"title": f"✗ {ev['title']} {FAILED.get(ev.get('conclusion'), 'fehlgeschlagen')}",
                "message": f"{ev['repo']} · {ev.get('branch') or '–'} · Lauf #{ev['number']}",
                "priority": 4, "tags": ["github", "x"], "click": ev["url"]}
    if k == "comment":
        what = "PR" if ev.get("is_pr") else "Issue"
        return {"title": f"💬 {ev['author']} zu {repo} #{ev['number']}",
                "message": (f"{what}: {_short(ev['title'], 120)}\n" if ev["title"] else "") + _short(ev.get("body", ""), 400),
                "priority": 3, "tags": ["github", "speech_balloon"], "click": ev["url"]}
    label = "Neuer PR" if k == "pr" else "Neues Issue"
    return {"title": f"{'⑂' if k == 'pr' else '🐙'} {label}: {repo} #{ev['number']}",
            "message": f"{_short(ev['title'], 200)}\nvon {ev['author']}",
            "priority": 3, "tags": ["github"], "click": ev["url"]}


def summary(evs: List[Dict]) -> Dict:
    lines = []
    for ev in evs[:10]:
        m = render(ev)
        lines.append("• " + m["title"])
    if len(evs) > 10:
        lines.append(f"… und {len(evs) - 10} weitere")
    fails = sum(1 for e in evs if e["kind"] == "run")
    return {"title": f"GitHub: {len(evs)} neue Ereignisse", "message": "\n".join(lines), "priority": 4 if fails else 3,
            "tags": ["github"]}


def publish(conn: sqlite3.Connection, topic_id: int, msg: Dict) -> None:
    row = conn.execute("SELECT * FROM ntfy_topics WHERE id = ?", (topic_id,)).fetchone()
    cfg = ntfy.topic_config(conn, row)
    if not cfg["topic"]:
        raise WebError("Topic-Name fehlt – bitte unter Verbindungen neu eintragen")
    body = {"topic": cfg["topic"], "title": msg["title"][:250], "message": msg["message"][:3000],
            "priority": int(msg.get("priority") or 3), "tags": msg.get("tags") or []}
    if msg.get("click", "").startswith("https://"):
        body["click"] = msg["click"]
    headers = ntfy.auth_headers(cfg)
    headers["Content-Type"] = "application/json"
    with open_url(cfg["server"].rstrip("/") + "/", method="POST", headers=headers,
                  body=json.dumps(body).encode("utf-8"), timeout=20) as r:
        r.read()


def wanted(c: Dict, own_login: str, ev: Dict) -> bool:
    flag = {"issue": "ev_issues", "pr": "ev_prs", "comment": "ev_comments", "run": "ev_runs"}[ev["kind"]]
    if not c[flag]:
        return False
    # Eigene Issues, PRs und Kommentare nicht melden – rote Workflows aber immer (da will man es ja wissen)
    if ev["kind"] != "run" and not c["include_own"] and own_login and ev.get("author", "").lower() == own_login.lower():
        return False
    return True


MAX_PENDING = 100


def _pending(conn: sqlite3.Connection, user_id: int) -> List[Dict]:
    row = conn.execute("SELECT pending FROM gh_bridge WHERE user_id = ?", (user_id,)).fetchone()
    try:
        return json.loads(row["pending"]) if row else []
    except ValueError:
        return []


def deliver(conn: sqlite3.Connection, user_id: int, events: List[Dict]) -> int:
    """Ereignisse filtern, entdoppeln und senden. Liefert die Zahl gemeldeter Ereignisse.
    Klappt das Senden nicht, bleiben sie in der Warteschlange und gehen beim nächsten Abgleich mit."""
    c = config(conn, user_id)
    if not (c["enabled"] and c["topic_id"]):
        return 0
    events = _pending(conn, user_id) + list(events)
    acc = conn.execute("SELECT login FROM gh_accounts WHERE user_id = ?", (user_id,)).fetchone()
    own = acc["login"] if acc else ""
    fresh, seen = [], set()
    for ev in events:
        if ev["key"] in seen or conn.execute("SELECT 1 FROM bridge_sent WHERE user_id = ? AND key = ?",
                                             (user_id, ev["key"])).fetchone():
            continue
        seen.add(ev["key"])
        if wanted(c, own, ev):
            fresh.append(ev)
    if not seen:
        return 0
    try:
        if len(fresh) > MAX_SINGLE:
            publish(conn, c["topic_id"], summary(fresh))
        else:
            for ev in fresh:
                publish(conn, c["topic_id"], render(ev))
    except WebError as e:
        # nicht als gesendet merken – beim nächsten Abgleich erneut versuchen
        conn.execute("UPDATE gh_bridge SET last_error = ?, pending = ? WHERE user_id = ?",
                     (f"Senden fehlgeschlagen: {e} – wird beim nächsten Abgleich nachgeholt"[:300],
                      json.dumps(fresh[-MAX_PENDING:]), user_id))
        return 0
    now = now_utc_str()
    conn.executemany("INSERT OR IGNORE INTO bridge_sent(user_id, key, sent_at) VALUES (?, ?, ?)",
                     [(user_id, k, now) for k in seen])
    if fresh:
        conn.execute("UPDATE gh_bridge SET last_sent = ?, last_error = '', sent_count = sent_count + ? WHERE user_id = ?",
                     (now, len(fresh), user_id))
    conn.execute("UPDATE gh_bridge SET pending = '[]' WHERE user_id = ?", (user_id,))
    return len(fresh)


def has_pending(conn: sqlite3.Connection, user_id: int) -> bool:
    return bool(_pending(conn, user_id))


def prune(conn: sqlite3.Connection) -> None:
    """Gemerkte Ereignisse nach 30 Tagen vergessen (so alt kommen sie über since= nicht mehr)."""
    conn.execute("DELETE FROM bridge_sent WHERE sent_at < ?", (to_utc_str(now_utc() - timedelta(days=30)),))


def send_test(conn: sqlite3.Connection, user_id: int) -> None:
    c = config(conn, user_id)
    if not c["topic_id"]:
        raise WebError("Noch kein Ziel-Topic gewählt")
    publish(conn, c["topic_id"], {"title": "🐙 Cockpit: GitHub-Meldungen", "priority": 3, "tags": ["github"],
                                  "message": "Test – so kommen neue Issues, PRs, Kommentare und rote Workflows aufs Handy."})


def topic_choices(conn: sqlite3.Connection, user_id: int) -> List[Dict]:
    return [{"id": r["id"], "name": r["name"], "send_only": bool(r["send_only"]), "server": r["server"]}
            for r in conn.execute("SELECT * FROM ntfy_topics WHERE user_id = ? ORDER BY send_only DESC, name", (user_id,))]


def out(conn: sqlite3.Connection, user_id: int) -> Dict:
    c = config(conn, user_id)
    topic: Optional[Dict] = None
    if c["topic_id"]:
        row = conn.execute("SELECT * FROM ntfy_topics WHERE id = ? AND user_id = ?", (c["topic_id"], user_id)).fetchone()
        if row:
            topic = {"id": row["id"], "name": row["name"], "server": row["server"], "send_only": bool(row["send_only"]),
                     "topic_masked": secretstore.masked(secretstore.get(conn, ntfy.topic_secret_keys(row["id"])[0]))}
    return {**c, "topic": topic, "topics": topic_choices(conn, user_id), "pending": len(_pending(conn, user_id))}
