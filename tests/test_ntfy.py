"""ntfy: Topics anlegen (pro Benutzer), Nachrichten empfangen, gelesen/löschen, Testnachricht, Sicherung ohne Topic-Namen."""
import gzip
import io
import json
import os
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import ntfy, secretstore
from app.db import connect
from app.main import app
from app.webclient import WebError, check_url

from .fresh import fresh_db

PW = os.environ["CKP_ADMIN_PASSWORD"]
TOPIC = "lapa-runner-ab12cd34ef56"


class FakeResp(io.BytesIO):
    status = 200

    def __init__(self, lines=()):
        super().__init__(b"".join(json.dumps(x).encode() + b"\n" for x in lines))


def msg(i, **kw):
    ev = {"id": f"m{i}", "time": 1763800000 + i, "event": "message", "topic": TOPIC, "message": f"Nachricht {i}"}
    ev.update(kw)
    return ev


@pytest.fixture()
def chef(tmp_path):
    with fresh_db(tmp_path):
        with TestClient(app) as c:
            assert c.post("/api/v1/auth/login", json={"username": "admin", "password": PW}).status_code == 200
            yield c


@pytest.fixture()
def calls(monkeypatch):
    log = []
    replies = {"lines": []}

    def fake_open(url, method="GET", headers=None, body=None, timeout=20):
        log.append({"url": url, "method": method, "headers": headers or {}, "body": body})
        return FakeResp(replies["lines"])
    monkeypatch.setattr(ntfy, "open_url", fake_open)
    return log, replies


def add_topic(c, **kw):
    body = {"server": "https://ntfy.sh", "topic": TOPIC, "name": "lapa-runner"}
    body.update(kw)
    r = c.post("/api/v1/ntfy/topics", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_topic_wird_verdeckt_gespeichert(chef):
    t = add_topic(chef, topic="ntfy.sh/" + TOPIC)  # Adresse aus der App einfügen klappt auch
    assert t["topic_set"] and t["topic_masked"] == "lapa…f56" and TOPIC not in json.dumps(t)
    assert t["public_server"] and not t["guessable"]
    conn = connect()
    try:
        assert secretstore.get(conn, f"ntfy_topic:{t['id']}") == TOPIC
        assert TOPIC not in json.dumps([dict(r) for r in conn.execute("SELECT * FROM ntfy_topics")])
    finally:
        conn.close()
    assert add_topic(chef, topic="lapalutschi")["guessable"]  # kurz, ohne Ziffern → Hinweis


def test_ungueltige_eingaben(chef):
    for bad in ("mit leerzeichen", "", "ä" * 3, "x" * 65):
        assert chef.post("/api/v1/ntfy/topics", json={"topic": bad}).status_code == 400
    for server in ("ftp://ntfy.sh", "http://127.0.0.1:8080", "http://localhost", "https://user:pw@ntfy.sh", "https://[::1]"):
        r = chef.post("/api/v1/ntfy/topics", json={"topic": TOPIC, "server": server})
        assert r.status_code == 400, server
    assert check_url("https://ntfy.example.de/") == "https://ntfy.example.de"
    assert check_url("http://192.168.1.20:8090") == "http://192.168.1.20:8090"


def test_store_event_und_filter(chef):
    t = add_topic(chef)
    conn = connect()
    try:
        assert ntfy.store_event(conn, t["id"], msg(1, title="Kommentar", priority=4, tags=["kommentar"],
                                                   click="https://lapalutschi.de/x"))
        assert not ntfy.store_event(conn, t["id"], msg(1))           # doppelt → ignoriert
        assert not ntfy.store_event(conn, t["id"], {"event": "keepalive", "id": "k"})
        assert ntfy.store_event(conn, t["id"], msg(2, priority=9, click="javascript:alert(1)",
                                                   attachment={"url": "data:x", "name": "a.png"}))
        assert ntfy.store_event(conn, t["id"], msg(3, priority=1))
    finally:
        conn.close()
    ms = chef.get("/api/v1/ntfy/messages").json()
    assert [m["title"] or m["message"] for m in ms] == ["Nachricht 3", "Nachricht 2", "Kommentar"]
    m2 = ms[1]
    assert m2["priority"] == 5 and m2["click"] == "" and m2["attach_url"] == ""   # nur echte Links
    assert ms[2]["tags"] == ["kommentar"] and ms[2]["click"] == "https://lapalutschi.de/x"
    assert len(chef.get("/api/v1/ntfy/messages?min_priority=4").json()) == 2
    assert len(chef.get("/api/v1/ntfy/messages?q=Kommentar").json()) == 1
    # gelesen
    assert chef.post("/api/v1/ntfy/messages/read", json={"ids": [ms[0]["id"]]}).json()["changed"] == 1
    assert len(chef.get("/api/v1/ntfy/messages?unread=true").json()) == 2
    ov = chef.get("/api/v1/overview").json()
    assert ov["ntfy"]["unread"] == 2 and len(ov["ntfy"]["latest"]) == 3
    chef.post("/api/v1/ntfy/messages/read", json={})
    assert chef.get("/api/v1/overview").json()["ntfy"]["unread"] == 0
    assert chef.post("/api/v1/ntfy/messages/delete-read").json()["deleted"] == 3
    assert chef.get("/api/v1/ntfy/messages").json() == []


def test_poll_und_testnachricht(chef, calls):
    log, replies = calls
    t = add_topic(chef, auth="token", secret="tk_geheim")
    replies["lines"] = [{"event": "open", "id": "o"}, msg(1), msg(2, title="Zwei")]
    assert chef.post(f"/api/v1/ntfy/topics/{t['id']}/poll").json() == {"new": 2}
    assert log[-1]["url"] == f"https://ntfy.sh/{TOPIC}/json?poll=1&since=all"
    assert log[-1]["headers"]["Authorization"] == "Bearer tk_geheim"
    replies["lines"] = [msg(3)]
    assert chef.post(f"/api/v1/ntfy/topics/{t['id']}/poll").json() == {"new": 1}
    assert log[-1]["url"].endswith("since=m2")                     # nur Neues seit der letzten Nachricht
    topic = chef.get("/api/v1/ntfy/topics").json()[0]
    assert topic["status"] == "verbunden" and topic["total"] == 3 and topic["unread"] == 3 and topic["secret_set"]
    assert "tk_geheim" not in json.dumps(topic)

    r = chef.post(f"/api/v1/ntfy/topics/{t['id']}/test")
    assert r.status_code == 200
    assert log[-1]["method"] == "POST" and log[-1]["url"] == f"https://ntfy.sh/{TOPIC}"
    assert log[-1]["headers"]["Title"] == "Cockpit-Test"


def test_basic_auth_und_fehler(chef, monkeypatch):
    t = add_topic(chef, server="https://push.example.de", auth="basic", auth_user="tim", secret="pw")
    conn = connect()
    try:
        cfg = ntfy.topic_config(conn, conn.execute("SELECT * FROM ntfy_topics WHERE id = ?", (t["id"],)).fetchone())
    finally:
        conn.close()
    assert ntfy.auth_headers(cfg) == {"Authorization": "Basic dGltOnB3"}

    def boom(*a, **kw):
        raise WebError("HTTP 403: forbidden", 403)
    monkeypatch.setattr(ntfy, "open_url", boom)
    r = chef.post(f"/api/v1/ntfy/topics/{t['id']}/poll")
    assert r.status_code == 502 and "403" in r.json()["detail"]
    assert chef.get("/api/v1/ntfy/topics").json()[0]["status"].startswith("Fehler")


def test_listener_stream(chef, calls):
    log, replies = calls
    t = add_topic(chef)
    replies["lines"] = [{"event": "open", "id": "o"}, {"event": "keepalive", "id": "k"}, msg(7, title="Live")]
    conn = connect()
    try:
        cfg = ntfy.topic_config(conn, conn.execute("SELECT * FROM ntfy_topics WHERE id = ?", (t["id"],)).fetchone())
    finally:
        conn.close()
    lst = ntfy._Listener(cfg)
    lst._stream()
    assert log[-1]["url"] == f"https://ntfy.sh/{TOPIC}/json?since=all"
    ms = chef.get("/api/v1/ntfy/messages").json()
    assert [m["title"] for m in ms] == ["Live"]
    lst._stream()                                                   # nach Neuverbindung: ab der letzten Nachricht
    assert log[-1]["url"].endswith("since=m7")
    assert len(chef.get("/api/v1/ntfy/messages").json()) == 1


def test_jeder_sieht_nur_seine_topics(chef):
    t = add_topic(chef)
    conn = connect()
    try:
        ntfy.store_event(conn, t["id"], msg(1))
    finally:
        conn.close()
    chef.post("/api/v1/users", json={"username": "anna", "display_name": "Anna", "password": "geheim123"})
    with TestClient(app) as anna:
        anna.post("/api/v1/auth/login", json={"username": "anna", "password": "geheim123"})
        assert anna.get("/api/v1/ntfy/topics").json() == []
        assert anna.get("/api/v1/ntfy/messages").json() == []
        assert anna.patch(f"/api/v1/ntfy/topics/{t['id']}", json={"name": "x"}).status_code == 404
        assert anna.delete(f"/api/v1/ntfy/topics/{t['id']}").status_code == 404
        assert anna.post(f"/api/v1/ntfy/topics/{t['id']}/test").status_code == 404
        mid = chef.get("/api/v1/ntfy/messages").json()[0]["id"]
        assert anna.delete(f"/api/v1/ntfy/messages/{mid}").status_code == 404
        assert anna.post("/api/v1/ntfy/messages/read", json={}).json()["changed"] == 0
        assert anna.get("/api/v1/overview").json()["ntfy"]["unread"] == 0


def test_aendern_und_loeschen(chef):
    t = add_topic(chef)
    conn = connect()
    try:
        ntfy.store_event(conn, t["id"], msg(1))
    finally:
        conn.close()
    r = chef.patch(f"/api/v1/ntfy/topics/{t['id']}", json={"name": "Blog", "color": "#aa3300", "active": False})
    assert r.json()["name"] == "Blog" and not r.json()["active"]
    r = chef.patch(f"/api/v1/ntfy/topics/{t['id']}", json={"topic": "anderes-topic-123456"})
    assert r.json()["topic_masked"] == "ande…456"
    conn = connect()
    try:
        assert conn.execute("SELECT last_msg_id FROM ntfy_topics").fetchone()[0] is None  # neues Topic: von vorn
    finally:
        conn.close()
    assert chef.delete(f"/api/v1/ntfy/topics/{t['id']}").json() == {"ok": True}
    conn = connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM secrets").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM ntfy_messages").fetchone()[0] == 0
    finally:
        conn.close()


def test_sicherung_ohne_topic_und_token(chef, tmp_path):
    t = add_topic(chef, auth="token", secret="tk_geheim")
    conn = connect()
    try:
        secretstore.put(conn, "gh_token:1", "github_pat_GEHEIM_1234567890")
    finally:
        conn.close()
    r = chef.post("/api/v1/backups")
    assert r.status_code == 200, r.text
    from app.config import settings
    gz = next((settings.data_dir / "backups").glob("cockpit_*.db.gz"))
    raw = gzip.decompress(gz.read_bytes())
    assert TOPIC.encode() not in raw and b"tk_geheim" not in raw and b"GEHEIM" not in raw
    db = tmp_path / "check.db"
    db.write_bytes(raw)
    c = sqlite3.connect(str(db))
    try:
        assert c.execute("SELECT COUNT(*) FROM secrets").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM ntfy_topics").fetchone()[0] == 1
    finally:
        c.close()
    # Wiederherstellen auf derselben NAS: Topic und Token bleiben erhalten
    name = gz.name
    assert chef.post(f"/api/v1/backups/{name}/restore", json={"confirm": name}).status_code == 200
    conn = connect()
    try:
        assert secretstore.get(conn, f"ntfy_topic:{t['id']}") == TOPIC
        assert secretstore.get(conn, "gh_token:1").startswith("github_pat_")
    finally:
        conn.close()


def test_prune(chef):
    t = add_topic(chef)
    conn = connect()
    try:
        conn.execute("UPDATE app_settings SET value = '3' WHERE key = 'ntfy_keep'")
        conn.execute("UPDATE app_settings SET value = '0' WHERE key = 'ntfy_keep_days'")
        for i in range(6):
            ntfy.store_event(conn, t["id"], msg(i))
        assert ntfy.prune(conn) == 3
        assert [r[0] for r in conn.execute("SELECT msg_id FROM ntfy_messages ORDER BY ts")] == ["m3", "m4", "m5"]
        # nach Alter: Standard 90 Tage
        import time
        conn.execute("UPDATE app_settings SET value = '90' WHERE key = 'ntfy_keep_days'")
        ntfy.store_event(conn, t["id"], msg(100, time=int(time.time()) - 5 * 86400))
        ntfy.store_event(conn, t["id"], msg(101, time=int(time.time()) - 91 * 86400))
        conn.execute("UPDATE app_settings SET value = '2000' WHERE key = 'ntfy_keep'")
        ntfy.prune(conn)
        assert [r[0] for r in conn.execute("SELECT msg_id FROM ntfy_messages")] == ["m100"]
    finally:
        conn.close()
    assert chef.patch("/api/v1/settings", json={"ntfy_keep_days": 30}).json()["ntfy_keep_days"] == 30
    assert chef.patch("/api/v1/settings", json={"ntfy_keep_days": -1}).status_code == 422
    conn = connect()
    try:
        pass
    finally:
        conn.close()
