"""ntfy-Topics und -Nachrichten – jeder Benutzer nur seine eigenen."""
import json
import sqlite3
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import ntfy, secretstore
from ..db import audit, get_db
from ..security import current_user
from ..timeutil import now_utc_str
from ..webclient import WebError

router = APIRouter(prefix="/api/v1/ntfy", tags=["ntfy"])

COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"


class TopicIn(BaseModel):
    server: str = Field("https://ntfy.sh", max_length=300)
    topic: Optional[str] = Field(None, max_length=300, description="Topic-Name oder die Adresse aus der App, z. B. ntfy.sh/mein-topic")
    name: Optional[str] = Field(None, max_length=60, description="Anzeigename")
    color: str = Field("#2b6cb0", pattern=COLOR_PATTERN)
    auth: str = Field("none", pattern="^(none|token|basic)$")
    auth_user: str = Field("", max_length=100)
    secret: Optional[str] = Field(None, max_length=500, description="Access-Token oder Passwort; leer = unverändert")
    active: bool = True


class TopicPatch(BaseModel):
    server: Optional[str] = Field(None, max_length=300)
    topic: Optional[str] = Field(None, max_length=300)
    name: Optional[str] = Field(None, max_length=60)
    color: Optional[str] = Field(None, pattern=COLOR_PATTERN)
    auth: Optional[str] = Field(None, pattern="^(none|token|basic)$")
    auth_user: Optional[str] = Field(None, max_length=100)
    secret: Optional[str] = Field(None, max_length=500)
    active: Optional[bool] = None


class ReadIn(BaseModel):
    ids: Optional[List[int]] = Field(None, max_length=1000, description="leer = alle (ggf. nur eines Topics)")
    topic_id: Optional[int] = None
    read: bool = True


def _own_topic(conn: sqlite3.Connection, user_id: int, topic_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM ntfy_topics WHERE id = ? AND user_id = ?", (topic_id, user_id)).fetchone()
    if not row:
        raise HTTPException(404, "Topic nicht gefunden")
    return row


def _fail(e: Exception):
    raise HTTPException(400, str(e))


@router.get("/topics")
def list_topics(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    rows = conn.execute("SELECT * FROM ntfy_topics WHERE user_id = ? ORDER BY name COLLATE NOCASE", (user["id"],)).fetchall()
    return [ntfy.row_out(conn, r) for r in rows]


@router.post("/topics", status_code=201)
def create_topic(data: TopicIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    try:
        server = ntfy.server_url(data.server)
        topic = ntfy.check_topic(data.topic or "")
    except ValueError as e:
        _fail(e)
    name = (data.name or "").strip() or topic.split("-")[0][:60] or topic[:60]
    cur = conn.execute("INSERT INTO ntfy_topics(user_id, server, name, color, auth, auth_user, active, created_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (user["id"], server, name, data.color, data.auth, data.auth_user.strip(), 1 if data.active else 0, now_utc_str()))
    tid = cur.lastrowid
    k_topic, k_secret = ntfy.topic_secret_keys(tid)
    secretstore.put(conn, k_topic, topic)
    secretstore.put(conn, k_secret, data.secret or "")
    audit(conn, user["id"], "ntfy_topic_created", f"topic:{tid}", f"{name} auf {server}")
    ntfy.changed()
    return ntfy.row_out(conn, _own_topic(conn, user["id"], tid))


@router.patch("/topics/{topic_id}")
def update_topic(topic_id: int, data: TopicPatch, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    row = _own_topic(conn, user["id"], topic_id)
    fields = {}
    try:
        if data.server is not None:
            fields["server"] = ntfy.server_url(data.server)
        if data.topic:
            topic = ntfy.check_topic(data.topic)
            secretstore.put(conn, ntfy.topic_secret_keys(topic_id)[0], topic)
            fields["last_msg_id"] = None  # neues Topic: wieder von vorn (was ntfy noch hat)
    except ValueError as e:
        _fail(e)
    if data.name is not None and data.name.strip():
        fields["name"] = data.name.strip()
    for key in ("color", "auth"):
        if getattr(data, key) is not None:
            fields[key] = getattr(data, key)
    if data.auth_user is not None:
        fields["auth_user"] = data.auth_user.strip()
    if data.active is not None:
        fields["active"] = 1 if data.active else 0
    if data.secret:
        secretstore.put(conn, ntfy.topic_secret_keys(topic_id)[1], data.secret)
    if fields.get("auth") == "none":
        secretstore.put(conn, ntfy.topic_secret_keys(topic_id)[1], "")
    if fields:
        conn.execute("UPDATE ntfy_topics SET " + ", ".join(f"{k} = ?" for k in fields) + " WHERE id = ?",
                     list(fields.values()) + [topic_id])
    changed = sorted(k for k in fields if k != "last_msg_id") + (["topic"] if data.topic else []) + (["zugang"] if data.secret else [])
    audit(conn, user["id"], "ntfy_topic_updated", f"topic:{topic_id}", f"{row['name']}: " + ", ".join(changed))
    ntfy.changed()
    return ntfy.row_out(conn, _own_topic(conn, user["id"], topic_id))


@router.delete("/topics/{topic_id}")
def delete_topic(topic_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    row = _own_topic(conn, user["id"], topic_id)
    conn.execute("DELETE FROM ntfy_topics WHERE id = ?", (topic_id,))
    for k in ntfy.topic_secret_keys(topic_id):
        secretstore.put(conn, k, "")
    audit(conn, user["id"], "ntfy_topic_deleted", f"topic:{topic_id}", row["name"])
    ntfy.changed()
    return {"ok": True}


@router.post("/topics/{topic_id}/test")
def test_topic(topic_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _own_topic(conn, user["id"], topic_id)
    try:
        ntfy.send_test(conn, topic_id, user["display_name"])
    except WebError as e:
        raise HTTPException(502, f"Senden fehlgeschlagen: {e}")
    audit(conn, user["id"], "ntfy_test", f"topic:{topic_id}")
    return {"ok": True, "message": "Testnachricht gesendet – sie sollte gleich hier und auf dem Handy erscheinen."}


@router.get("/topics/{topic_id}/reveal")
def reveal_topic(topic_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Topic-Namen im Klartext – nur für den eigenen Benutzer (zum Abonnieren in der ntfy-App)."""
    row = _own_topic(conn, user["id"], topic_id)
    topic = secretstore.get(conn, ntfy.topic_secret_keys(topic_id)[0])
    audit(conn, user["id"], "ntfy_reveal", f"topic:{topic_id}", row["name"])
    return {"topic": topic, "url": row["server"].rstrip("/") + "/" + topic}


@router.post("/topics/{topic_id}/poll")
def poll_topic(topic_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Jetzt abholen, was ntfy noch zwischengespeichert hat."""
    _own_topic(conn, user["id"], topic_id)
    try:
        new = ntfy.poll(conn, topic_id)
    except WebError as e:
        ntfy.set_status(conn, topic_id, f"Fehler: {e}")
        raise HTTPException(502, f"Abrufen fehlgeschlagen: {e}")
    return {"new": new}


def _msg_out(r) -> dict:
    return {"id": r["id"], "topic_id": r["topic_id"], "topic": r["topic_name"], "color": r["topic_color"], "ts": r["ts"],
            "title": r["title"], "message": r["message"], "priority": r["priority"], "tags": json.loads(r["tags"] or "[]"),
            "click": r["click"], "attach_url": r["attach_url"], "attach_name": r["attach_name"], "read": bool(r["is_read"])}


@router.get("/messages")
def list_messages(
    topic_id: Optional[int] = None,
    unread: bool = False,
    min_priority: int = Query(1, ge=1, le=5),
    q: Optional[str] = Query(None, max_length=100),
    before_id: Optional[int] = None,
    limit: int = Query(100, ge=1, le=500),
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    where, args = " WHERE t.user_id = ? AND m.priority >= ?", [user["id"], min_priority]
    if topic_id:
        where += " AND m.topic_id = ?"
        args.append(topic_id)
    if unread:
        where += " AND m.is_read = 0"
    if q and q.strip():
        where += " AND (m.title LIKE ? OR m.message LIKE ? OR m.tags LIKE ?)"
        args += [f"%{q.strip()}%"] * 3
    if before_id:
        where += " AND m.id < ?"
        args.append(before_id)
    rows = conn.execute("SELECT m.*, t.name AS topic_name, t.color AS topic_color FROM ntfy_messages m "
                        "JOIN ntfy_topics t ON t.id = m.topic_id" + where + " ORDER BY m.ts DESC, m.id DESC LIMIT ?",
                        args + [limit]).fetchall()
    return [_msg_out(r) for r in rows]


@router.post("/messages/read")
def mark_read(data: ReadIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    sql = ("UPDATE ntfy_messages SET is_read = ? WHERE topic_id IN (SELECT id FROM ntfy_topics WHERE user_id = ?)")
    args = [1 if data.read else 0, user["id"]]
    if data.topic_id:
        sql += " AND topic_id = ?"
        args.append(data.topic_id)
    if data.ids:
        sql += " AND id IN (" + ",".join("?" * len(data.ids)) + ")"
        args += data.ids
    n = conn.execute(sql, args).rowcount
    return {"changed": n}


@router.delete("/messages/{msg_id}")
def delete_message(msg_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    n = conn.execute("DELETE FROM ntfy_messages WHERE id = ? AND topic_id IN (SELECT id FROM ntfy_topics WHERE user_id = ?)",
                     (msg_id, user["id"])).rowcount
    if not n:
        raise HTTPException(404, "Nachricht nicht gefunden")
    return {"ok": True}


@router.post("/messages/delete-read")
def delete_read(topic_id: Optional[int] = None, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    sql = "DELETE FROM ntfy_messages WHERE is_read = 1 AND topic_id IN (SELECT id FROM ntfy_topics WHERE user_id = ?)"
    args = [user["id"]]
    if topic_id:
        sql += " AND topic_id = ?"
        args.append(topic_id)
    n = conn.execute(sql, args).rowcount
    if n:
        audit(conn, user["id"], "ntfy_cleared", "", f"{n} gelesene Nachrichten")
    return {"deleted": n}
