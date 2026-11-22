"""GitHub: Token, Repo-Auswahl, Abgleich (ohne PRs, ETag/since), Aktionen, fremde Repos, Rechte pro Benutzer."""
import json
import os
import re

import pytest
from fastapi.testclient import TestClient

from app import github, secretstore
from app.db import connect
from app.main import app
from app.webclient import WebError

from .fresh import fresh_db

PW = os.environ["CKP_ADMIN_PASSWORD"]
TOKEN = "github_pat_" + "A1b2C3d4" * 6


def issue(n, title, state="open", labels=(), updated="2026-11-20T10:00:00Z", pr=False, comments=0):
    i = {"number": n, "title": title, "state": state, "user": {"login": "ralf"}, "assignees": [],
         "labels": [{"name": lb, "color": "d73a4a"} for lb in labels], "comments": comments, "body": f"Text {n}",
         "html_url": f"https://github.com/rinkelzz/zeiterfassung/issues/{n}",
         "created_at": "2026-11-19T08:00:00Z", "updated_at": updated, "closed_at": None}
    if pr:
        i["pull_request"] = {"url": "x"}
    return i


class FakeGitHub:
    def __init__(self):
        self.calls = []
        self.repos = [
            {"full_name": "rinkelzz/zeiterfassung", "private": False, "permissions": {"push": True}, "default_branch": "main"},
            {"full_name": "rinkelzz/cockpit", "private": False, "permissions": {"push": True}},
        ]
        self.issues = {"rinkelzz/zeiterfassung": [issue(48, "Ruhezeit-Warnung", labels=["enhancement"], comments=1),
                                                  issue(47, "Export bricht ab", labels=["bug"]),
                                                  issue(46, "Ein Pull Request", pr=True)]}
        self.fail = None
        self.actions_forbidden = False
        self.comments = []
        self.workflows = {"workflows": [{"id": 11, "name": "Tests", "path": ".github/workflows/ci.yml", "state": "active"},
                                        {"id": 12, "name": "Release", "path": ".github/workflows/release.yml", "state": "active"}]}
        self.runs = {"workflow_runs": [
            {"id": 901, "workflow_id": 11, "name": "Tests", "run_number": 7, "head_branch": "main", "event": "push",
             "status": "completed", "conclusion": "failure", "actor": {"login": "rinkelzz"},
             "html_url": "https://github.com/rinkelzz/zeiterfassung/actions/runs/901",
             "created_at": "2026-11-22T10:00:00Z", "updated_at": "2026-11-22T10:03:00Z"},
            {"id": 900, "workflow_id": 11, "name": "Tests", "run_number": 6, "head_branch": "main", "event": "push",
             "status": "completed", "conclusion": "success", "actor": {"login": "rinkelzz"}, "html_url": "x",
             "created_at": "2026-11-21T10:00:00Z", "updated_at": "2026-11-21T10:03:00Z"},
            {"id": 899, "workflow_id": 12, "name": "Release", "run_number": 3, "head_branch": "main", "event": "workflow_dispatch",
             "status": "completed", "conclusion": "success", "actor": {"login": "rinkelzz"}, "html_url": "x",
             "created_at": "2026-11-20T10:00:00Z", "updated_at": "2026-11-20T10:09:00Z"}]}

    def __call__(self, url, method="GET", headers=None, payload=None, timeout=20):
        assert url.startswith("https://api.github.com/")
        path = url[len("https://api.github.com"):]
        self.calls.append((method, path, payload, dict(headers or {})))
        if self.fail:
            raise self.fail
        if (headers or {}).get("Authorization") != "Bearer " + TOKEN:
            raise WebError("HTTP 401: Bad credentials", 401)
        if path == "/user":
            return 200, {}, {"login": "rinkelzz"}
        if path.startswith("/user/repos"):
            return 200, {}, self.repos
        m = re.match(r"^/repos/([^/]+/[^/?]+)(/.*)?$", path.split("?")[0])
        full, rest = m.group(1), m.group(2) or ""
        if rest.startswith("/actions"):
            if self.actions_forbidden:
                raise WebError("HTTP 403: Resource not accessible by personal access token", 403)
            if rest == "/actions/workflows" and method == "GET":
                return 200, {}, self.workflows
            if rest == "/actions/runs" and method == "GET":
                return 200, {}, self.runs
            m3 = re.match(r"^/actions/workflows/(\d+)/dispatches$", rest)
            if m3 and method == "POST":
                if m3.group(1) == "11":
                    raise WebError("HTTP 422: Workflow does not have 'workflow_dispatch' trigger", 422)
                return 204, {}, None
        if rest == "" and method == "GET":
            if full == "fremd/projekt":
                return 200, {}, {"full_name": "fremd/projekt", "private": False, "has_issues": True,
                                 "permissions": {"push": False, "pull": True}}
            raise WebError("HTTP 404: Not Found", 404)
        if rest == "/issues/comments" and method == "GET":
            return 200, {}, [c for c in self.comments if c["_repo"] == full]
        if rest == "/issues" and method == "GET":
            return 200, {}, list(self.issues.get(full, []))
        m2 = re.match(r"^/issues/(\d+)(/comments|/labels)?$", rest)
        if rest == "/labels":
            return 200, {}, [{"name": "bug", "color": "d73a4a"}, {"name": "enhancement", "color": "a2eeef"}]
        if m2:
            n = int(m2.group(1))
            cur = next(i for i in self.issues[full] if i["number"] == n)
            if m2.group(2) == "/comments" and method == "GET":
                return 200, {}, [{"user": {"login": "ralf"}, "body": "Bitte prüfen", "created_at": "2026-11-20T09:00:00Z"}]
            if m2.group(2) == "/comments" and method == "POST":
                cur["comments"] += 1
                cur["updated_at"] = "2026-11-21T12:00:00Z"
                return 201, {}, {"id": 1}
            if m2.group(2) == "/labels" and method == "PUT":
                cur["labels"] = [{"name": x, "color": "ededed"} for x in payload["labels"]]
                return 200, {}, cur["labels"]
            if method == "PATCH":
                cur["state"] = payload["state"]
                return 200, {}, cur
            return 200, {}, cur
        raise AssertionError(f"unerwartet: {method} {path}")


@pytest.fixture()
def gh(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(github, "request_json", fake)
    return fake


@pytest.fixture()
def chef(tmp_path):
    with fresh_db(tmp_path):
        with TestClient(app) as c:
            assert c.post("/api/v1/auth/login", json={"username": "admin", "password": PW}).status_code == 200
            yield c


def setup_token(c):
    r = c.put("/api/v1/github/token", json={"token": TOKEN})
    assert r.status_code == 200, r.text
    return r.json()


def test_token_und_repos(chef, gh):
    assert chef.put("/api/v1/github/token", json={"token": "kein token"}).status_code == 400
    assert chef.put("/api/v1/github/token", json={"token": "github_pat_" + "x" * 40}).status_code == 400  # GitHub sagt 401
    acc = setup_token(chef)
    assert acc["login"] == "rinkelzz" and acc["token_set"] and TOKEN not in json.dumps(acc)
    assert acc["token_masked"].startswith("github_pat_") and acc["token_masked"].endswith("4")
    assert [r["full_name"] for r in acc["repos"]] == ["rinkelzz/cockpit", "rinkelzz/zeiterfassung"]
    assert not any(r["selected"] for r in acc["repos"])
    # Token liegt nur in secrets
    conn = connect()
    try:
        assert secretstore.get(conn, "gh_token:1") == TOKEN
    finally:
        conn.close()
    # Token entfernen
    acc = chef.put("/api/v1/github/token", json={"token": ""}).json()
    assert not acc["token_set"] and acc["login"] == ""


def test_abgleich_und_aktionen(chef, gh):
    acc = setup_token(chef)
    zeit = next(r for r in acc["repos"] if r["full_name"] == "rinkelzz/zeiterfassung")
    repos = chef.put("/api/v1/github/repos/selection", json={"selected": [zeit["id"]]}).json()
    assert [r["full_name"] for r in repos if r["selected"]] == ["rinkelzz/zeiterfassung"]
    r = chef.post("/api/v1/github/sync").json()
    assert r == {"repos": 1, "changed": 3, "errors": []}             # 2 Issues + 1 PR
    issue_calls = lambda: [c[1] for c in gh.calls if "/issues?" in c[1]]
    assert issue_calls()[-1] == "/repos/rinkelzz/zeiterfassung/issues?state=open&per_page=100"
    chef.post("/api/v1/github/sync")
    assert "state=all" in issue_calls()[-1] and "since=" in issue_calls()[-1]   # danach nur Änderungen

    alle = chef.get("/api/v1/github/issues").json()["issues"]
    assert [(i["number"], i["is_pr"]) for i in alle] == [(48, False), (47, False), (46, True)]
    assert [i["number"] for i in chef.get("/api/v1/github/issues?kind=pr").json()["issues"]] == [46]
    lst = chef.get("/api/v1/github/issues?kind=issue").json()
    assert [i["number"] for i in lst["issues"]] == [48, 47] and lst["labels"] == ["bug", "enhancement"]
    assert all(i["unseen"] for i in lst["issues"])
    assert [i["number"] for i in chef.get("/api/v1/github/issues?label=bug").json()["issues"]] == [47]
    assert [i["number"] for i in chef.get("/api/v1/github/issues?q=%2347").json()["issues"]] == [47]
    assert [i["number"] for i in chef.get("/api/v1/github/issues?q=ruhezeit").json()["issues"]] == [48]
    ov = chef.get("/api/v1/overview").json()["github"]
    assert ov["open"] == 2 and ov["open_prs"] == 1 and ov["unseen"] == 3 and ov["repos"][0]["full_name"] == "rinkelzz/zeiterfassung"

    iid = lst["issues"][0]["id"]
    d = chef.get(f"/api/v1/github/issues/{iid}").json()
    assert d["body"] == "Text 48" and d["comment_list"][0]["body"] == "Bitte prüfen" and d["can_push"]
    assert chef.get("/api/v1/overview").json()["github"]["unseen"] == 2   # angesehen

    d = chef.post(f"/api/v1/github/issues/{iid}/comment", json={"body": "Danke Ralf!"}).json()
    assert ("POST", "/repos/rinkelzz/zeiterfassung/issues/48/comments", {"body": "Danke Ralf!"}) == gh.calls[-3][:3]
    assert d["comments"] == 2 and not d["unseen"]

    d = chef.put(f"/api/v1/github/issues/{iid}/labels", json={"labels": ["bug", "enhancement"]}).json()
    assert [lb["name"] for lb in d["labels"]] == ["bug", "enhancement"]
    assert [lb["name"] for lb in chef.get(f"/api/v1/github/issues/{iid}/labels").json()] == ["bug", "enhancement"]

    d = chef.post(f"/api/v1/github/issues/{iid}/state", json={"state": "closed", "reason": "not_planned"}).json()
    assert d["state"] == "closed"
    patch = [c for c in gh.calls if c[0] == "PATCH"][-1]
    assert patch[2] == {"state": "closed", "state_reason": "not_planned"}
    assert [i["number"] for i in chef.get("/api/v1/github/issues?kind=issue").json()["issues"]] == [47]
    assert [i["number"] for i in chef.get("/api/v1/github/issues?state=closed").json()["issues"]] == [48]
    d = chef.post(f"/api/v1/github/issues/{iid}/state", json={"state": "open"}).json()
    assert d["state"] == "open"

    # Kommentieren & schließen in einem
    d = chef.post(f"/api/v1/github/issues/{iid}/comment", json={"body": "Erledigt in 0.34", "close": True}).json()
    assert d["state"] == "closed"

    audit = chef.get("/api/v1/audit?category=github").json()["entries"]
    labels = [a["label"] for a in audit]
    assert "Issue kommentiert" in labels and "Issue geschlossen" in labels and "Labels geändert" in labels
    assert TOKEN not in json.dumps(audit)


def test_fremdes_repo(chef, gh):
    setup_token(chef)
    assert chef.post("/api/v1/github/repos", json={"full_name": "kaputt"}).status_code == 400
    assert chef.post("/api/v1/github/repos", json={"full_name": "gibt/esnicht"}).status_code == 400
    repos = chef.post("/api/v1/github/repos", json={"full_name": "https://github.com/fremd/projekt"}).json()
    fr = next(r for r in repos if r["full_name"] == "fremd/projekt")
    assert fr["manual"] and fr["selected"] and not fr["can_push"]
    # Entfernen: von Hand hinzugefügte verschwinden, eigene werden nur abgewählt
    repos = chef.delete(f"/api/v1/github/repos/{fr['id']}").json()
    assert "fremd/projekt" not in [r["full_name"] for r in repos]


def test_fehler_werden_verstaendlich(chef, gh):
    setup_token(chef)
    acc = chef.get("/api/v1/github/account").json()
    chef.put("/api/v1/github/repos/selection", json={"selected": [r["id"] for r in acc["repos"]]})
    gh.fail = WebError("HTTP 403: API rate limit exceeded", 403, {"x-ratelimit-remaining": "0"})
    r = chef.post("/api/v1/github/sync").json()
    assert r["repos"] == 0 and "Abfragelimit" in r["errors"][0] and len(r["errors"]) == 1   # bricht gleich ab
    assert "Abfragelimit" in chef.get("/api/v1/github/account").json()["last_error"]


def test_jeder_nur_mit_eigenem_token(chef, gh):
    acc = setup_token(chef)
    chef.put("/api/v1/github/repos/selection", json={"selected": [r["id"] for r in acc["repos"]]})
    chef.post("/api/v1/github/sync")
    iid = chef.get("/api/v1/github/issues").json()["issues"][0]["id"]
    chef.post("/api/v1/users", json={"username": "anna", "display_name": "Anna", "password": "geheim123"})
    with TestClient(app) as anna:
        anna.post("/api/v1/auth/login", json={"username": "anna", "password": "geheim123"})
        a = anna.get("/api/v1/github/account").json()
        assert not a["token_set"] and a["repos"] == []
        assert anna.get("/api/v1/github/issues").json()["issues"] == []
        assert anna.get(f"/api/v1/github/issues/{iid}").status_code == 404
        assert anna.post(f"/api/v1/github/issues/{iid}/comment", json={"body": "x"}).status_code == 404
        assert anna.post(f"/api/v1/github/issues/{iid}/state", json={"state": "closed"}).status_code == 404
        assert anna.post("/api/v1/github/sync").status_code == 400
        assert anna.put("/api/v1/github/repos/selection", json={"selected": [1, 2]}).json() == []


def test_zeitplan_sync_due(chef, gh):
    acc = setup_token(chef)
    chef.put("/api/v1/github/repos/selection", json={"selected": [acc["repos"][1]["id"]]})
    conn = connect()
    try:
        assert len(github.sync_due(conn)) == 1
        assert github.sync_due(conn) == []          # gerade erst abgeglichen
    finally:
        conn.close()


def test_zeitformat_vergleichbar():
    assert github._ts("2026-11-20T10:00:00Z") == "2026-11-20T10:00:00+00:00"
    assert github._ts(None) is None


def test_actions_laeufe_und_starten(chef, gh):
    acc = setup_token(chef)
    zeit = next(r for r in acc["repos"] if r["full_name"] == "rinkelzz/zeiterfassung")
    chef.put("/api/v1/github/repos/selection", json={"selected": [zeit["id"]]})
    chef.post("/api/v1/github/sync")
    a = chef.get("/api/v1/github/actions").json()
    repo = a["repos"][0]
    assert [w["name"] for w in repo["workflows"]] == ["Release", "Tests"]
    tests_wf = next(w for w in repo["workflows"] if w["name"] == "Tests")
    assert tests_wf["last_run"]["conclusion"] == "failure" and tests_wf["last_run"]["run_number"] == 7
    assert [f["name"] for f in a["failing"]] == ["Tests"]                       # nur der neueste Lauf zählt
    ov = chef.get("/api/v1/overview").json()["github"]
    assert len(ov["failing"]) == 1 and ov["running"] == 0
    # Release starten (workflow_dispatch) auf dem Standard-Branch
    r = chef.post(f"/api/v1/github/actions/{zeit['id']}/workflows/12/dispatch", json={})
    assert r.status_code == 200 and "Release" in r.json()["message"]
    assert gh.calls[-1][:3] == ("POST", "/repos/rinkelzz/zeiterfassung/actions/workflows/12/dispatches", {"ref": "main"})
    # Workflow ohne workflow_dispatch → verständliche Meldung
    r = chef.post(f"/api/v1/github/actions/{zeit['id']}/workflows/11/dispatch", json={})
    assert r.status_code == 400 and "workflow_dispatch" in r.json()["detail"]
    assert chef.post(f"/api/v1/github/actions/{zeit['id']}/workflows/12/dispatch", json={"ref": "../x"}).status_code == 400
    assert chef.post(f"/api/v1/github/actions/{zeit['id']}/workflows/99/dispatch", json={}).status_code == 400
    # nach dem Lauf: wieder grün
    gh.runs["workflow_runs"].insert(0, dict(gh.runs["workflow_runs"][0], id=902, run_number=8, conclusion="success",
                                            created_at="2026-11-22T11:00:00Z"))
    a = chef.post(f"/api/v1/github/actions/{zeit['id']}/refresh").json()
    assert a["failing"] == []
    assert "Workflow gestartet" in [x["label"] for x in chef.get("/api/v1/audit?category=github").json()["entries"]]


def test_actions_ohne_recht_stoert_issues_nicht(chef, gh):
    acc = setup_token(chef)
    chef.put("/api/v1/github/repos/selection", json={"selected": [r["id"] for r in acc["repos"]]})
    gh.actions_forbidden = True
    r = chef.post("/api/v1/github/sync").json()
    assert r["errors"] == [] and r["changed"] == 3
    repo = next(x for x in chef.get("/api/v1/github/actions").json()["repos"] if x["full_name"] == "rinkelzz/zeiterfassung")
    assert "Actions: Read" in repo["actions_error"] and repo["workflows"] == []


def test_actions_nur_eigene(chef, gh):
    acc = setup_token(chef)
    rid = acc["repos"][0]["id"]
    chef.post("/api/v1/users", json={"username": "anna", "display_name": "Anna", "password": "geheim123"})
    with TestClient(app) as anna:
        anna.post("/api/v1/auth/login", json={"username": "anna", "password": "geheim123"})
        assert anna.post(f"/api/v1/github/actions/{rid}/workflows/12/dispatch", json={}).status_code == 400
        assert anna.post(f"/api/v1/github/actions/{rid}/refresh").status_code == 400
        assert anna.get("/api/v1/github/actions").json()["repos"] == []


def test_textbausteine(chef):
    assert chef.get("/api/v1/github/snippets").json() == []
    s = chef.post("/api/v1/github/snippets", json={"title": "Danke", "body": "Danke {autor} für #{nummer}!"}).json()
    assert chef.put(f"/api/v1/github/snippets/{s['id']}", json={"title": "Danke!", "body": "x"}).json()["title"] == "Danke!"
    assert chef.post("/api/v1/github/snippets", json={"title": "", "body": "x"}).status_code == 422
    chef.post("/api/v1/users", json={"username": "anna", "display_name": "Anna", "password": "geheim123"})
    with TestClient(app) as anna:
        anna.post("/api/v1/auth/login", json={"username": "anna", "password": "geheim123"})
        assert anna.get("/api/v1/github/snippets").json() == []
        assert anna.delete(f"/api/v1/github/snippets/{s['id']}").status_code == 404
    assert chef.delete(f"/api/v1/github/snippets/{s['id']}").json() == {"ok": True}


def test_suche_ueber_alles(chef, gh):
    from app import ntfy
    acc = setup_token(chef)
    chef.put("/api/v1/github/repos/selection", json={"selected": [r["id"] for r in acc["repos"]]})
    chef.post("/api/v1/github/sync")
    t = chef.post("/api/v1/ntfy/topics", json={"topic": "suche-test-1234567890"}).json()
    conn = connect()
    try:
        ntfy.store_event(conn, t["id"], {"event": "message", "id": "a", "time": 1, "title": "Export fertig", "message": "ok"})
    finally:
        conn.close()
    r = chef.get("/api/v1/search?q=export").json()
    assert [m["title"] for m in r["messages"]] == ["Export fertig"] and [i["number"] for i in r["issues"]] == [47]
    assert [i["number"] for i in chef.get("/api/v1/search?q=%2348").json()["issues"]] == [48]
    assert chef.get("/api/v1/search?q=x").status_code == 422
    chef.post("/api/v1/users", json={"username": "anna", "display_name": "Anna", "password": "geheim123"})
    with TestClient(app) as anna:
        anna.post("/api/v1/auth/login", json={"username": "anna", "password": "geheim123"})
        assert anna.get("/api/v1/search?q=export").json() == {"messages": [], "issues": []}
