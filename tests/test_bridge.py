"""Brücke GitHub → ntfy: neue Issues, PRs, Kommentare und rote Workflows als Push – ohne eigene, ohne doppelte."""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import bridge, github
from app.db import connect
from app.main import app
from app.webclient import WebError

from .fresh import fresh_db
from .test_github import TOKEN, FakeGitHub, issue

PW = os.environ["CKP_ADMIN_PASSWORD"]


def jetzt(minuten=0):
    return (datetime.now(timezone.utc) + timedelta(minutes=minuten)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture()
def gh(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(github, "request_json", fake)
    return fake


@pytest.fixture()
def pushes(monkeypatch):
    sent = {"list": [], "fail": None}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    def fake_open(url, method="GET", headers=None, body=None, timeout=20):
        if sent["fail"]:
            raise sent["fail"]
        sent["list"].append({"url": url, "headers": headers, **json.loads(body.decode("utf-8"))})
        return Resp()
    monkeypatch.setattr(bridge, "open_url", fake_open)
    return sent


@pytest.fixture()
def chef(tmp_path, gh):
    with fresh_db(tmp_path):
        with TestClient(app) as c:
            assert c.post("/api/v1/auth/login", json={"username": "admin", "password": PW}).status_code == 200
            acc = c.put("/api/v1/github/token", json={"token": TOKEN}).json()
            zeit = next(r for r in acc["repos"] if r["full_name"] == "rinkelzz/zeiterfassung")
            c.put("/api/v1/github/repos/selection", json={"selected": [zeit["id"]]})
            c.post("/api/v1/github/sync")                 # erster Abgleich: alles bekannt, nichts „neu“
            c.zeit_id = zeit["id"]
            yield c


def setup_bridge(c):
    r = c.post("/api/v1/github/bridge/topic", json={})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["new_topic"].startswith("cockpit-github-") and len(b["new_topic"]) == 31
    assert b["enabled"] and b["topic"]["send_only"] and b["new_url"] == "https://ntfy.sh/" + b["new_topic"]
    return b


def test_neues_topic_nur_senden(chef):
    b = setup_bridge(chef)
    topics = chef.get("/api/v1/ntfy/topics").json()
    assert topics[0]["send_only"] and topics[0]["name"] == "GitHub-Meldungen"
    # wird nicht abonniert
    from app import ntfy
    conn = connect()
    try:
        assert not conn.execute("SELECT 1 FROM ntfy_topics WHERE active = 1 AND send_only = 0").fetchone()
    finally:
        conn.close()
    # Klartext nur für den Besitzer
    r = chef.get(f"/api/v1/ntfy/topics/{b['topic']['id']}/reveal").json()
    assert r["topic"] == b["new_topic"]
    chef.post("/api/v1/users", json={"username": "anna", "display_name": "Anna", "password": "geheim123"})
    with TestClient(app) as anna:
        anna.post("/api/v1/auth/login", json={"username": "anna", "password": "geheim123"})
        assert anna.get(f"/api/v1/ntfy/topics/{b['topic']['id']}/reveal").status_code == 404
        assert anna.put("/api/v1/github/bridge", json={"topic_id": b["topic"]["id"]}).status_code == 404
        assert anna.get("/api/v1/github/bridge").json()["topic"] is None
    assert ntfy  # noqa


def test_ereignisse_werden_gemeldet(chef, gh, pushes):
    b = setup_bridge(chef)
    gh.issues["rinkelzz/zeiterfassung"] += [
        dict(issue(50, "Absturz beim Export", updated=jetzt()), created_at=jetzt(), user={"login": "fremder"}),
        dict(issue(51, "Mein eigener PR", pr=True, updated=jetzt()), created_at=jetzt(), user={"login": "rinkelzz"}),
        dict(issue(52, "Fremder PR", pr=True, updated=jetzt()), created_at=jetzt(), user={"login": "helfer"}),
    ]
    gh.comments = [
        {"_repo": "rinkelzz/zeiterfassung", "id": 7001, "user": {"login": "ralf"}, "body": "Bei mir auch!",
         "created_at": jetzt(), "issue_url": "https://api.github.com/repos/rinkelzz/zeiterfassung/issues/48",
         "html_url": "https://github.com/rinkelzz/zeiterfassung/issues/48#issuecomment-7001"},
        {"_repo": "rinkelzz/zeiterfassung", "id": 7002, "user": {"login": "rinkelzz"}, "body": "Danke!",
         "created_at": jetzt(), "issue_url": "https://api.github.com/repos/rinkelzz/zeiterfassung/issues/48", "html_url": "x"},
        {"_repo": "rinkelzz/zeiterfassung", "id": 6000, "user": {"login": "ralf"}, "body": "alt, nur bearbeitet",
         "created_at": "2026-01-01T00:00:00Z", "issue_url": "https://api.github.com/repos/rinkelzz/zeiterfassung/issues/48",
         "html_url": "x"},
    ]
    gh.runs["workflow_runs"].insert(0, dict(gh.runs["workflow_runs"][0], id=950, run_number=9, conclusion="failure",
                                            actor={"login": "rinkelzz"}, created_at=jetzt()))
    r = chef.post("/api/v1/github/sync").json()
    titles = [p["title"] for p in pushes["list"]]
    assert r["pushed"] == 4, titles
    assert "🐙 Neues Issue: zeiterfassung #50" in titles
    assert "⑂ Neuer PR: zeiterfassung #52" in titles                 # eigener PR #51 nicht
    assert "💬 ralf zu zeiterfassung #48" in titles                   # eigener Kommentar nicht, alter nicht
    assert "✗ Tests fehlgeschlagen" in titles                         # rote Workflows immer, auch eigene
    p = next(x for x in pushes["list"] if x["title"].startswith("💬"))
    assert p["topic"] == b["new_topic"] and p["url"] == "https://ntfy.sh/" and "Bei mir auch!" in p["message"]
    assert p["click"].startswith("https://github.com/")
    run = next(x for x in pushes["list"] if x["title"].startswith("✗"))
    assert run["priority"] == 4 and "main" in run["message"]
    # nochmal abgleichen: nichts doppelt
    n = len(pushes["list"])
    chef.post("/api/v1/github/sync")
    assert len(pushes["list"]) == n
    st = chef.get("/api/v1/github/bridge").json()
    assert st["sent_count"] == 4 and st["last_error"] == ""


def test_filter_eigene_und_repo(chef, gh, pushes):
    setup_bridge(chef)
    chef.put("/api/v1/github/bridge", json={"ev_issues": False, "include_own": True})
    gh.issues["rinkelzz/zeiterfassung"] += [
        dict(issue(60, "Issue", updated=jetzt()), created_at=jetzt(), user={"login": "fremder"}),
        dict(issue(61, "Eigener PR", pr=True, updated=jetzt()), created_at=jetzt(), user={"login": "rinkelzz"}),
    ]
    chef.post("/api/v1/github/sync")
    assert [p["title"] for p in pushes["list"]] == ["⑂ Neuer PR: zeiterfassung #61"]  # Issues aus, eigene an
    # Repo stummschalten
    repos = chef.put(f"/api/v1/github/repos/{chef.zeit_id}/push", json={"push": False}).json()
    assert not next(r for r in repos if r["id"] == chef.zeit_id)["push"]
    gh.issues["rinkelzz/zeiterfassung"].append(dict(issue(62, "PR", pr=True, updated=jetzt()), created_at=jetzt(),
                                                     user={"login": "x"}))
    chef.post("/api/v1/github/sync")
    assert len(pushes["list"]) == 1
    # Brücke aus: nichts
    chef.put(f"/api/v1/github/repos/{chef.zeit_id}/push", json={"push": True})
    chef.put("/api/v1/github/bridge", json={"enabled": False})
    gh.issues["rinkelzz/zeiterfassung"].append(dict(issue(63, "PR", pr=True, updated=jetzt()), created_at=jetzt(),
                                                     user={"login": "x"}))
    chef.post("/api/v1/github/sync")
    assert len(pushes["list"]) == 1


def test_sammelmeldung_und_wiederholen(chef, gh, pushes):
    setup_bridge(chef)
    for n in range(70, 80):
        gh.issues["rinkelzz/zeiterfassung"].append(dict(issue(n, f"Neu {n}", updated=jetzt()), created_at=jetzt(),
                                                        user={"login": "bot"}))
    pushes["fail"] = WebError("nicht erreichbar (timeout)")
    chef.post("/api/v1/github/sync")
    assert pushes["list"] == [] and "fehlgeschlagen" in chef.get("/api/v1/github/bridge").json()["last_error"]
    pushes["fail"] = None
    assert chef.get("/api/v1/github/bridge").json()["pending"] == 10
    chef.post("/api/v1/github/sync")                       # nichts Neues – die Warteschlange geht trotzdem raus
    assert len(pushes["list"]) == 1
    s = pushes["list"][0]
    assert s["title"] == "GitHub: 10 neue Ereignisse" and s["message"].count("•") == 10
    b = chef.get("/api/v1/github/bridge").json()
    assert b["pending"] == 0 and b["last_error"] == ""
    chef.post("/api/v1/github/sync")
    assert len(pushes["list"]) == 1                        # und nicht doppelt


def test_testmeldung(chef, pushes):
    assert chef.post("/api/v1/github/bridge/test").status_code == 502          # noch kein Topic
    setup_bridge(chef)
    r = chef.post("/api/v1/github/bridge/test")
    assert r.status_code == 200 and pushes["list"][0]["title"] == "🐙 Cockpit: GitHub-Meldungen"


def test_vorhandenes_topic_waehlen(chef, gh, pushes):
    t = chef.post("/api/v1/ntfy/topics", json={"topic": "mein-handy-topic-12345"}).json()
    b = chef.put("/api/v1/github/bridge", json={"topic_id": t["id"], "enabled": True}).json()
    assert b["topic"]["id"] == t["id"] and b["enabled"]
    gh.issues["rinkelzz/zeiterfassung"].append(dict(issue(90, "X", updated=jetzt()), created_at=jetzt(), user={"login": "y"}))
    chef.post("/api/v1/github/sync")
    assert pushes["list"][0]["topic"] == "mein-handy-topic-12345"
