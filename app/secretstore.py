"""Geheime Werte (GitHub-Token, ntfy-Topic-Name, ntfy-Zugangsdaten).

Liegen in einer eigenen Tabelle, die beim Sichern geleert wird – so landet nichts davon in einer
Sicherung. Die Oberfläche bekommt sie nie zurück, nur „gespeichert“ bzw. eine verdeckte Vorschau.
"""
import sqlite3
from typing import Optional


def get(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM secrets WHERE key = ?", (key,)).fetchone()
    return row[0] if row else ""


def put(conn: sqlite3.Connection, key: str, value: Optional[str]) -> None:
    if value:
        conn.execute("INSERT INTO secrets(key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
    else:
        conn.execute("DELETE FROM secrets WHERE key = ?", (key,))


def drop_prefix(conn: sqlite3.Connection, prefix: str) -> None:
    conn.execute("DELETE FROM secrets WHERE key LIKE ? ESCAPE '\\'",
                 (prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",))


def masked(value: str, keep: int = 4) -> str:
    """Verdeckte Vorschau, z. B. „lapa…31e“ – genug zum Wiedererkennen, zu wenig zum Mitlesen."""
    if not value:
        return ""
    if len(value) <= keep * 2 + 2:
        return "•" * len(value)
    return value[:keep] + "…" + value[-3:]


def prune(conn: sqlite3.Connection) -> None:
    """Werte ohne zugehörigen Datensatz entfernen (z. B. nach dem Wiederherstellen einer älteren Sicherung)."""
    for key, in conn.execute("SELECT key FROM secrets").fetchall():
        kind, _, ref = key.partition(":")
        if not ref.isdigit():
            continue
        if kind in ("ntfy_topic", "ntfy_secret"):
            ok = conn.execute("SELECT 1 FROM ntfy_topics WHERE id = ?", (int(ref),)).fetchone()
        elif kind == "gh_token":
            ok = conn.execute("SELECT 1 FROM users WHERE id = ?", (int(ref),)).fetchone()
        else:
            continue
        if not ok:
            conn.execute("DELETE FROM secrets WHERE key = ?", (key,))
