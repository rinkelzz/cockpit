"""GitHub-Konto, Repo-Auswahl, Issues und Aktionen – jeder Benutzer mit seinem eigenen Token."""
import sqlite3
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import github, secretstore
from ..db import audit, get_db
from ..github import GitHubError
from ..security import current_user
from ..timeutil import now_utc_str

router = APIRouter(prefix="/api/v1/github", tags=["GitHub"])


class TokenIn(BaseModel):
    token: str = Field("", max_length=300, description="leer = Token entfernen")


class SelectIn(BaseModel):
    selected: List[int] = Field(default_factory=list, max_length=1000, description="IDs der Repos, die angezeigt werden")


class AddRepoIn(BaseModel):
    full_name: str = Field(..., max_length=200)


class CommentIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=65000)
    close: bool = False


class StateIn(BaseModel):
    state: str = Field(..., pattern="^(open|closed)$")
    reason: str = Field("completed", pattern="^(completed|not_planned)$")


class LabelsIn(BaseModel):
    labels: List[str] = Field(default_factory=list, max_length=30)


def _err(e: GitHubError):
    raise HTTPException(400, str(e))


def _account(conn: sqlite3.Connection, user_id: int) -> dict:
    acc = conn.execute("SELECT * FROM gh_accounts WHERE user_id = ?", (user_id,)).fetchone()
    token = github.get_token(conn, user_id)
    return {"token_set": bool(token), "token_masked": secretstore.masked(token, 11), "login": acc["login"] if acc else "",
            "last_sync": acc["last_sync"] if acc else None, "last_error": acc["last_error"] if acc else ""}


def _repos(conn: sqlite3.Connection, user_id: int) -> list:
    rows = conn.execute(
        "SELECT r.*, (SELECT COUNT(*) FROM gh_issues i WHERE i.repo_id = r.id AND i.state = 'open') AS open_count "
        "FROM gh_repos r WHERE r.user_id = ? ORDER BY r.selected DESC, r.full_name COLLATE NOCASE", (user_id,)).fetchall()
    return [{"id": r["id"], "full_name": r["full_name"], "selected": bool(r["selected"]), "manual": bool(r["manual"]),
             "private": bool(r["private"]), "can_push": bool(r["can_push"]), "synced_at": r["synced_at"], "error": r["error"],
             "open": r["open_count"]} for r in rows]


@router.get("/account")
def get_account(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return {**_account(conn, user["id"]), "repos": _repos(conn, user["id"])}


@router.put("/token")
def set_token(data: TokenIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    try:
        info = github.save_token(conn, user["id"], data.token)
        if info["login"]:
            github.refresh_repos(conn, user["id"])
    except GitHubError as e:
        _err(e)
    audit(conn, user["id"], "gh_token_set" if info["login"] else "gh_token_removed", "", info["login"])
    return {**_account(conn, user["id"]), "repos": _repos(conn, user["id"])}


@router.post("/repos/refresh")
def refresh_repos(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    try:
        github.refresh_repos(conn, user["id"])
    except GitHubError as e:
        _err(e)
    return _repos(conn, user["id"])


@router.put("/repos/selection")
def select_repos(data: SelectIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    ids = set(data.selected)
    names = []
    for r in conn.execute("SELECT id, full_name FROM gh_repos WHERE user_id = ?", (user["id"],)).fetchall():
        conn.execute("UPDATE gh_repos SET selected = ? WHERE id = ?", (1 if r["id"] in ids else 0, r["id"]))
        if r["id"] in ids:
            names.append(r["full_name"])
    audit(conn, user["id"], "gh_repos_selected", "", ", ".join(names)[:1500] or "keine")
    return _repos(conn, user["id"])


@router.post("/repos", status_code=201)
def add_repo(data: AddRepoIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if not github.get_token(conn, user["id"]):
        raise HTTPException(400, "Bitte zuerst einen GitHub-Token eintragen")
    try:
        rid = github.add_repo(conn, user["id"], data.full_name)
        repo = conn.execute("SELECT * FROM gh_repos WHERE id = ?", (rid,)).fetchone()
        github.sync_repo(conn, repo, github.get_token(conn, user["id"]))
    except GitHubError as e:
        _err(e)
    audit(conn, user["id"], "gh_repo_added", f"repo:{rid}", repo["full_name"])
    return _repos(conn, user["id"])


@router.delete("/repos/{repo_id}")
def remove_repo(repo_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Von Hand hinzugefügtes Repo wieder entfernen (Repos des Kontos werden nur abgewählt)."""
    row = conn.execute("SELECT * FROM gh_repos WHERE id = ? AND user_id = ?", (repo_id, user["id"])).fetchone()
    if not row:
        raise HTTPException(404, "Repo nicht gefunden")
    if row["manual"]:
        conn.execute("DELETE FROM gh_repos WHERE id = ?", (repo_id,))
    else:
        conn.execute("UPDATE gh_repos SET selected = 0 WHERE id = ?", (repo_id,))
    return _repos(conn, user["id"])


@router.post("/sync")
def sync_now(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if not github.get_token(conn, user["id"]):
        raise HTTPException(400, "Noch kein GitHub-Token eingetragen")
    return github.sync_user(conn, user["id"])


SELECT_ISSUES = ("SELECT i.*, r.full_name, r.can_push FROM gh_issues i JOIN gh_repos r ON r.id = i.repo_id "
                 "WHERE r.user_id = ? AND r.selected = 1")


@router.get("/issues")
def list_issues(
    state: str = Query("open", pattern="^(open|closed|all)$"),
    repo_id: Optional[int] = None,
    label: Optional[str] = Query(None, max_length=50),
    q: Optional[str] = Query(None, max_length=100),
    limit: int = Query(300, ge=1, le=1000),
    user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    sql, args = SELECT_ISSUES, [user["id"]]
    if state != "all":
        sql += " AND i.state = ?"
        args.append(state)
    if repo_id:
        sql += " AND i.repo_id = ?"
        args.append(repo_id)
    if q and q.strip():
        v = q.strip().lstrip("#")
        if v.isdigit():
            sql += " AND i.number = ?"
            args.append(int(v))
        else:
            sql += " AND (i.title LIKE ? OR i.author LIKE ?)"
            args += [f"%{v}%"] * 2
    rows = conn.execute(sql + " ORDER BY i.updated_at DESC, i.number DESC LIMIT ?", args + [limit]).fetchall()
    out = [github.issue_out(r) for r in rows]
    if label:
        out = [i for i in out if any(lb["name"].lower() == label.lower() for lb in i["labels"])]
    labels = sorted({lb["name"] for i in out for lb in i["labels"]} | ({label} if label else set()), key=str.lower)
    return {"issues": out, "labels": labels}


def _own_issue(conn, user_id, issue_id):
    row = conn.execute(SELECT_ISSUES.replace("AND r.selected = 1", "") + " AND i.id = ?", (user_id, issue_id)).fetchone()
    if not row:
        raise HTTPException(404, "Issue nicht gefunden")
    return row


@router.get("/issues/{issue_id}")
def get_issue(issue_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    row = _own_issue(conn, user["id"], issue_id)
    conn.execute("UPDATE gh_issues SET seen_at = ? WHERE id = ?", (max(now_utc_str(), row["updated_at"]), issue_id))
    out = github.issue_out(row)
    out["unseen"] = False
    out["body"] = row["body"]
    try:
        out["comment_list"] = github.comments(conn, user["id"], issue_id) if row["comments"] else []
        out["comments_error"] = ""
    except GitHubError as e:
        out["comment_list"] = []
        out["comments_error"] = str(e)
    return out


def _label(row) -> str:
    return f"{row['full_name']}#{row['number']}"


@router.post("/issues/{issue_id}/comment")
def add_comment(issue_id: int, data: CommentIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    row = _own_issue(conn, user["id"], issue_id)
    try:
        github.comment(conn, user["id"], issue_id, data.body)
        audit(conn, user["id"], "gh_comment", f"issue:{issue_id}", _label(row))
        if data.close:
            github.set_state(conn, user["id"], issue_id, "closed")
            audit(conn, user["id"], "gh_closed", f"issue:{issue_id}", _label(row))
    except GitHubError as e:
        _err(e)
    return get_issue(issue_id, user, conn)


@router.post("/issues/{issue_id}/state")
def change_state(issue_id: int, data: StateIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    row = _own_issue(conn, user["id"], issue_id)
    try:
        github.set_state(conn, user["id"], issue_id, data.state, data.reason)
    except GitHubError as e:
        _err(e)
    audit(conn, user["id"], "gh_closed" if data.state == "closed" else "gh_reopened", f"issue:{issue_id}",
          _label(row) + (" (nicht geplant)" if data.state == "closed" and data.reason == "not_planned" else ""))
    return get_issue(issue_id, user, conn)


@router.get("/issues/{issue_id}/labels")
def available_labels(issue_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _own_issue(conn, user["id"], issue_id)
    try:
        return github.repo_labels(conn, user["id"], issue_id)
    except GitHubError as e:
        _err(e)


@router.put("/issues/{issue_id}/labels")
def put_labels(issue_id: int, data: LabelsIn, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    row = _own_issue(conn, user["id"], issue_id)
    try:
        github.set_labels(conn, user["id"], issue_id, data.labels)
    except GitHubError as e:
        _err(e)
    audit(conn, user["id"], "gh_labels", f"issue:{issue_id}", _label(row) + ": " + (", ".join(data.labels) or "keine"))
    return get_issue(issue_id, user, conn)


# --- Übersicht (Startseite) ----------------------------------------------------

overview_router = APIRouter(prefix="/api/v1", tags=["Übersicht"])


@overview_router.get("/overview")
def overview(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    from .. import ntfy
    from ..timeutil import now_utc, to_utc_str
    from datetime import timedelta
    uid = user["id"]
    topics = conn.execute("SELECT * FROM ntfy_topics WHERE user_id = ? ORDER BY name COLLATE NOCASE", (uid,)).fetchall()
    unread = conn.execute("SELECT COUNT(*) FROM ntfy_messages m JOIN ntfy_topics t ON t.id = m.topic_id "
                          "WHERE t.user_id = ? AND m.is_read = 0", (uid,)).fetchone()[0]
    latest = conn.execute("SELECT m.*, t.name AS topic_name, t.color AS topic_color FROM ntfy_messages m "
                          "JOIN ntfy_topics t ON t.id = m.topic_id WHERE t.user_id = ? ORDER BY m.ts DESC, m.id DESC LIMIT 6",
                          (uid,)).fetchall()
    day_ago = to_utc_str(now_utc() - timedelta(days=1))
    repos = conn.execute(
        "SELECT r.id, r.full_name, r.error, "
        " SUM(CASE WHEN i.state = 'open' THEN 1 ELSE 0 END) AS open_count, "
        " SUM(CASE WHEN i.state = 'open' AND (i.seen_at IS NULL OR i.updated_at > i.seen_at) THEN 1 ELSE 0 END) AS unseen, "
        " MAX(i.updated_at) AS last_update "
        "FROM gh_repos r LEFT JOIN gh_issues i ON i.repo_id = r.id WHERE r.user_id = ? AND r.selected = 1 "
        "GROUP BY r.id ORDER BY open_count DESC, r.full_name COLLATE NOCASE", (uid,)).fetchall()
    new_issues = conn.execute("SELECT COUNT(*) FROM gh_issues i JOIN gh_repos r ON r.id = i.repo_id "
                              "WHERE r.user_id = ? AND r.selected = 1 AND i.created_at >= ?", (uid, day_ago)).fetchone()[0]
    from .ntfy import _msg_out
    return {
        "ntfy": {"unread": unread, "topics": [ntfy.row_out(conn, t) for t in topics], "latest": [_msg_out(m) for m in latest]},
        "github": {**_account(conn, uid),
                   "open": sum(r["open_count"] or 0 for r in repos), "unseen": sum(r["unseen"] or 0 for r in repos),
                   "new_24h": new_issues,
                   "repos": [{"id": r["id"], "full_name": r["full_name"], "open": r["open_count"] or 0, "unseen": r["unseen"] or 0,
                              "last_update": r["last_update"], "error": r["error"]} for r in repos]},
    }
