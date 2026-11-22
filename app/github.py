"""GitHub: Repos und Issues abgleichen, kommentieren, schließen, Labels setzen.

Nur REST-API (kein GraphQL). Jeder Benutzer hinterlegt seinen eigenen Token (fine-grained,
Rechte „Issues: Lesen und Schreiben“ + „Metadata: Lesen“). Der Token liegt in secrets
(gh_token:<user_id>) und steht nie in einer Sicherung.

Abgleich: beim ersten Mal alle offenen Issues, danach nur, was sich seit dem letzten Abgleich
geändert hat (?state=all&since=…). Pull Requests werden übersprungen.
"""
import json
import re
import sqlite3
import urllib.parse
from datetime import timedelta
from typing import Dict, List, Optional

from . import secretstore
from .db import get_setting
from .timeutil import now_utc, now_utc_str, to_utc_str
from .webclient import WebError, request_json

API = "https://api.github.com"
REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
MAX_PAGES = 10   # 1000 Issues pro Abgleich und Repo reichen dicke


class GitHubError(Exception):
    pass


def token_key(user_id: int) -> str:
    return f"gh_token:{user_id}"


def get_token(conn: sqlite3.Connection, user_id: int) -> str:
    return secretstore.get(conn, token_key(user_id))


def _headers(token: str) -> Dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = "Bearer " + token
    return h


def _explain(e: WebError) -> str:
    if e.status == 401:
        return "GitHub lehnt den Token ab (abgelaufen oder falsch) – bitte unter Verbindungen neu eintragen"
    if e.status == 403 and e.headers.get("x-ratelimit-remaining") == "0":
        return "GitHub-Abfragelimit erreicht – der nächste Abgleich klappt nach ein paar Minuten wieder"
    if e.status == 403:
        return "Keine Berechtigung (dem Token fehlt das Recht dafür) – " + str(e)
    if e.status == 404:
        return "Nicht gefunden (oder kein Zugriff mit diesem Token)"
    if e.status == 410:
        return "Issues sind in diesem Repo abgeschaltet"
    if e.status == 422:
        return "GitHub hat die Eingabe abgelehnt – " + str(e)
    return "GitHub: " + str(e)


def call(token: str, method: str, path: str, payload=None, etag: Optional[str] = None):
    """API-Aufruf. Liefert (Status, Header, Daten)."""
    h = _headers(token)
    if etag:
        h["If-None-Match"] = etag
    try:
        return request_json(API + path, method=method, headers=h, payload=payload, timeout=25)
    except WebError as e:
        raise GitHubError(_explain(e))


def _next_link(headers: Dict) -> Optional[str]:
    for part in (headers.get("link") or "").split(","):
        m = re.search(r'<https://api\.github\.com([^>]+)>;\s*rel="next"', part)
        if m:
            return m.group(1)
    return None


def _paged(token: str, path: str) -> List[Dict]:
    out: List[Dict] = []
    for _ in range(MAX_PAGES):
        _st, hdrs, data = call(token, "GET", path)
        out.extend(data or [])
        path = _next_link(hdrs)
        if not path:
            break
    return out


# --- Konto & Repos -----------------------------------------------------------

def check_token(token: str) -> Dict:
    """Wer bin ich? Wirft GitHubError bei ungültigem Token."""
    _st, _h, data = call(token, "GET", "/user")
    return {"login": data.get("login", "")}


def save_token(conn: sqlite3.Connection, user_id: int, token: str) -> Dict:
    token = (token or "").strip()
    if not token:
        secretstore.put(conn, token_key(user_id), "")
        conn.execute("DELETE FROM gh_accounts WHERE user_id = ?", (user_id,))
        return {"login": ""}
    if not re.match(r"^[A-Za-z0-9_]{20,255}$", token):
        raise GitHubError("Das sieht nicht wie ein GitHub-Token aus (beginnt meist mit github_pat_ oder ghp_)")
    info = check_token(token)
    secretstore.put(conn, token_key(user_id), token)
    conn.execute("INSERT INTO gh_accounts(user_id, login, checked_at) VALUES (?, ?, ?) "
                 "ON CONFLICT(user_id) DO UPDATE SET login = excluded.login, checked_at = excluded.checked_at, last_error = ''",
                 (user_id, info["login"], now_utc_str()))
    return info


def _store_repo(conn: sqlite3.Connection, user_id: int, r: Dict, manual: bool = False, select: Optional[bool] = None) -> int:
    perms = r.get("permissions") or {}
    can_push = 1 if (perms.get("push") or perms.get("triage") or perms.get("maintain") or perms.get("admin")) else 0
    full = r["full_name"]
    conn.execute(
        "INSERT INTO gh_repos(user_id, full_name, private, can_push, manual, selected) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(user_id, full_name) DO UPDATE SET private = excluded.private, can_push = excluded.can_push, "
        "full_name = excluded.full_name",
        (user_id, full, 1 if r.get("private") else 0, can_push, 1 if manual else 0, 1 if select else 0))
    row = conn.execute("SELECT id FROM gh_repos WHERE user_id = ? AND full_name = ?", (user_id, full)).fetchone()
    if select is not None:
        conn.execute("UPDATE gh_repos SET selected = ? WHERE id = ?", (1 if select else 0, row[0]))
    return row[0]


def refresh_repos(conn: sqlite3.Connection, user_id: int) -> int:
    """Repos des Kontos holen (eigene, Organisationen, als Mitarbeiter). Auswahl bleibt erhalten."""
    token = get_token(conn, user_id)
    if not token:
        raise GitHubError("Noch kein GitHub-Token eingetragen")
    repos = _paged(token, "/user/repos?per_page=100&sort=pushed&affiliation=owner,collaborator,organization_member")
    for r in repos:
        _store_repo(conn, user_id, r)
    return len(repos)


def add_repo(conn: sqlite3.Connection, user_id: int, full_name: str) -> int:
    """Beliebiges (z. B. fremdes öffentliches) Repo per owner/name hinzufügen und auswählen."""
    full_name = (full_name or "").strip().strip("/")
    m = re.match(r"^(?:https?://github\.com/)?([^/\s]+/[^/\s]+?)(?:\.git)?/?$", full_name)
    if m:
        full_name = m.group(1)
    if not REPO_RE.match(full_name):
        raise GitHubError("Bitte im Format besitzer/repo angeben, z. B. rinkelzz/cockpit")
    _st, _h, data = call(get_token(conn, user_id), "GET", "/repos/" + full_name)
    if not data.get("has_issues", True):
        raise GitHubError("Bei diesem Repo sind Issues abgeschaltet")
    return _store_repo(conn, user_id, data, manual=True, select=True)


# --- Issues ------------------------------------------------------------------

def _labels(issue: Dict) -> str:
    out = []
    for lb in issue.get("labels") or []:
        if isinstance(lb, dict):
            out.append({"name": str(lb.get("name", ""))[:50], "color": re.sub(r"[^0-9a-fA-F]", "", str(lb.get("color", "")))[:6]})
    return json.dumps(out)


def _ts(value) -> Optional[str]:
    """GitHub-Zeit („…Z“) im gleichen Format wie die App speichern („…+00:00“), damit Vergleiche stimmen."""
    if not value:
        return None
    v = str(value)
    return v[:-1] + "+00:00" if v.endswith("Z") else v


def store_issue(conn: sqlite3.Connection, repo_id: int, i: Dict) -> None:
    if i.get("pull_request"):
        return
    conn.execute(
        "INSERT INTO gh_issues(repo_id, number, title, state, labels, author, assignees, comments, body, html_url, "
        "created_at, updated_at, closed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(repo_id, number) DO UPDATE SET title = excluded.title, state = excluded.state, labels = excluded.labels, "
        "author = excluded.author, assignees = excluded.assignees, comments = excluded.comments, body = excluded.body, "
        "html_url = excluded.html_url, updated_at = excluded.updated_at, closed_at = excluded.closed_at",
        (repo_id, int(i["number"]), str(i.get("title") or "")[:500], "closed" if i.get("state") == "closed" else "open",
         _labels(i), str((i.get("user") or {}).get("login") or "")[:100],
         json.dumps([str(a.get("login", ""))[:100] for a in (i.get("assignees") or []) if isinstance(a, dict)]),
         int(i.get("comments") or 0), str(i.get("body") or "")[:60000], str(i.get("html_url") or "")[:500],
         _ts(i.get("created_at")) or now_utc_str(), _ts(i.get("updated_at")) or now_utc_str(), _ts(i.get("closed_at"))))


def sync_repo(conn: sqlite3.Connection, repo: sqlite3.Row, token: str) -> int:
    """Issues eines Repos abgleichen. Liefert die Anzahl geänderter Issues."""
    started = now_utc()
    if repo["synced_at"]:
        since = repo["synced_at"]  # schon mit 2 Minuten Überlappung gespeichert (siehe unten)
        path = f"/repos/{repo['full_name']}/issues?state=all&per_page=100&sort=updated&direction=asc&since=" + urllib.parse.quote(since)
    else:
        path = f"/repos/{repo['full_name']}/issues?state=open&per_page=100"
    try:
        issues = _paged(token, path)
    except GitHubError as e:
        conn.execute("UPDATE gh_repos SET error = ? WHERE id = ?", (str(e)[:300], repo["id"]))
        raise
    n = 0
    for i in issues:
        if not i.get("pull_request"):
            store_issue(conn, repo["id"], i)
            n += 1
    conn.execute("UPDATE gh_repos SET synced_at = ?, error = '' WHERE id = ?",
                 (to_utc_str(started - timedelta(minutes=2)), repo["id"]))
    return n


def sync_user(conn: sqlite3.Connection, user_id: int) -> Dict:
    token = get_token(conn, user_id)
    if not token:
        return {"repos": 0, "changed": 0, "errors": []}
    res = {"repos": 0, "changed": 0, "errors": []}
    for repo in conn.execute("SELECT * FROM gh_repos WHERE user_id = ? AND selected = 1", (user_id,)).fetchall():
        try:
            res["changed"] += sync_repo(conn, repo, token)
            res["repos"] += 1
        except GitHubError as e:
            res["errors"].append(f"{repo['full_name']}: {e}")
            if "Abfragelimit" in str(e) or "Token" in str(e):
                break
    conn.execute("UPDATE gh_accounts SET last_sync = ?, last_error = ? WHERE user_id = ?",
                 (now_utc_str(), "; ".join(res["errors"])[:500], user_id))
    return res


def sync_due(conn: sqlite3.Connection) -> List[Dict]:
    """Vom Zeitplan aufgerufen: alle Benutzer abgleichen, deren letzter Abgleich lange genug her ist."""
    minutes = max(2, int(get_setting(conn, "gh_sync_minutes") or 5))
    limit = to_utc_str(now_utc() - timedelta(minutes=minutes))
    out = []
    for row in conn.execute("SELECT a.user_id FROM gh_accounts a JOIN users u ON u.id = a.user_id "
                            "WHERE u.active = 1 AND (a.last_sync IS NULL OR a.last_sync <= ?)", (limit,)).fetchall():
        out.append(sync_user(conn, row["user_id"]))
    return out


# --- Einzelnes Issue: lesen und Aktionen --------------------------------------

def _repo_of(conn: sqlite3.Connection, user_id: int, issue_id: int):
    row = conn.execute("SELECT i.*, r.full_name, r.can_push, r.user_id FROM gh_issues i JOIN gh_repos r ON r.id = i.repo_id "
                       "WHERE i.id = ? AND r.user_id = ?", (issue_id, user_id)).fetchone()
    if not row:
        raise GitHubError("Issue nicht gefunden")
    return row


def comments(conn: sqlite3.Connection, user_id: int, issue_id: int) -> List[Dict]:
    row = _repo_of(conn, user_id, issue_id)
    data = _paged(get_token(conn, user_id), f"/repos/{row['full_name']}/issues/{row['number']}/comments?per_page=100")
    return [{"author": (c.get("user") or {}).get("login", ""), "body": c.get("body") or "", "created_at": c.get("created_at"),
             "html_url": c.get("html_url", "")} for c in data]


def _refresh(conn: sqlite3.Connection, token: str, row) -> None:
    _st, _h, data = call(token, "GET", f"/repos/{row['full_name']}/issues/{row['number']}")
    store_issue(conn, row["repo_id"], data)


def comment(conn: sqlite3.Connection, user_id: int, issue_id: int, body: str) -> None:
    body = (body or "").strip()
    if not body:
        raise GitHubError("Der Kommentar ist leer")
    row = _repo_of(conn, user_id, issue_id)
    token = get_token(conn, user_id)
    call(token, "POST", f"/repos/{row['full_name']}/issues/{row['number']}/comments", {"body": body[:65000]})
    _refresh(conn, token, row)


def set_state(conn: sqlite3.Connection, user_id: int, issue_id: int, state: str, reason: str = "completed") -> None:
    if state not in ("open", "closed"):
        raise GitHubError("Unbekannter Status")
    row = _repo_of(conn, user_id, issue_id)
    payload = {"state": state}
    if state == "closed":
        payload["state_reason"] = reason if reason in ("completed", "not_planned") else "completed"
    token = get_token(conn, user_id)
    call(token, "PATCH", f"/repos/{row['full_name']}/issues/{row['number']}", payload)
    _refresh(conn, token, row)


def repo_labels(conn: sqlite3.Connection, user_id: int, issue_id: int) -> List[Dict]:
    row = _repo_of(conn, user_id, issue_id)
    data = _paged(get_token(conn, user_id), f"/repos/{row['full_name']}/labels?per_page=100")
    return [{"name": lb.get("name", ""), "color": lb.get("color", "")} for lb in data]


def set_labels(conn: sqlite3.Connection, user_id: int, issue_id: int, labels: List[str]) -> None:
    row = _repo_of(conn, user_id, issue_id)
    token = get_token(conn, user_id)
    clean = [str(x).strip()[:50] for x in labels if str(x).strip()][:30]
    call(token, "PUT", f"/repos/{row['full_name']}/issues/{row['number']}/labels", {"labels": clean})
    _refresh(conn, token, row)


def issue_out(row) -> Dict:
    return {"id": row["id"], "repo": row["full_name"], "repo_id": row["repo_id"], "number": row["number"], "title": row["title"],
            "state": row["state"], "labels": json.loads(row["labels"] or "[]"), "author": row["author"],
            "assignees": json.loads(row["assignees"] or "[]"), "comments": row["comments"], "html_url": row["html_url"],
            "created_at": row["created_at"], "updated_at": row["updated_at"], "closed_at": row["closed_at"],
            "can_push": bool(row["can_push"]), "unseen": not row["seen_at"] or row["updated_at"] > row["seen_at"]}
