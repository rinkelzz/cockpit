"""Datenbank aus 0.1 (Schema 2) auf den aktuellen Stand bringen."""
import sqlite3

from app.db import MIGRATIONS, SCHEMA_VERSION, migrate


def test_von_0_1_auf_aktuell(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "alt.db"), isolation_level=None)
    conn.row_factory = sqlite3.Row
    for v in (1, 2):
        MIGRATIONS[v](conn)
    conn.execute("PRAGMA user_version = 2")
    conn.execute("INSERT INTO users(username, display_name, created_at) VALUES ('tim', 'Tim', '2026-11-22T00:00:00+00:00')")
    conn.execute("INSERT INTO gh_repos(user_id, full_name, selected, synced_at) VALUES (1, 'rinkelzz/x', 1, '2026-11-22T10:00:00+00:00')")
    conn.execute("INSERT INTO gh_issues(repo_id, number, title, state, created_at, updated_at) "
                 "VALUES (1, 5, 'Alt', 'open', '2026-11-20T00:00:00+00:00', '2026-11-20T00:00:00+00:00')")
    assert migrate(conn) == 2
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    # PRs kamen in 0.1 nicht mit → beim nächsten Abgleich alles neu holen
    assert conn.execute("SELECT synced_at FROM gh_repos").fetchone()[0] is None
    row = conn.execute("SELECT is_pr, draft, title FROM gh_issues").fetchone()
    assert tuple(row) == (0, 0, "Alt")
    assert migrate(conn) == SCHEMA_VERSION   # zweimal ist harmlos
    conn.close()
