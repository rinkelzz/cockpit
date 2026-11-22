"""SQLite-Datenbank: Schema, schrittweise Migrationen (PRAGMA user_version) und Verbindungen.

Neue Tabellen oder Spalten kommen IMMER als neuer Migrationsschritt dazu – bestehende Schritte
werden nie verändert. So kommt jede Datenbank (auch eine alte Sicherung) Schritt für Schritt
auf den aktuellen Stand, ohne dass Daten verloren gehen.
"""
import secrets
import sqlite3
from typing import Callable, Dict, Iterator

from .config import settings
from .timeutil import now_utc_str


def _columns(conn: sqlite3.Connection, table: str) -> set:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _run(conn: sqlite3.Connection, script: str) -> None:
    """Mehrere Anweisungen einzeln ausführen (executescript würde die laufende Transaktion beenden)."""
    for stmt in script.split(";\n"):
        if stmt.strip():
            conn.execute(stmt)


def _m1_basis(conn: sqlite3.Connection) -> None:
    """Version 0.1: Benutzer, Sitzungen, Änderungsprotokoll, Einstellungen."""
    _run(conn, """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name  TEXT NOT NULL,
    email         TEXT,
    password_hash TEXT,                       -- NULL = Anmeldung nur mit DSM-Konto
    is_admin      INTEGER NOT NULL DEFAULT 0, -- 1 = Verwaltung (Benutzer, System), 0 = nur eigenes Cockpit
    active        INTEGER NOT NULL DEFAULT 1,
    theme         TEXT,                       -- eigenes Design, NULL = Standard der Firma
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,
    actor_id  INTEGER,
    action    TEXT NOT NULL,
    target    TEXT,
    details   TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);

CREATE TABLE IF NOT EXISTS app_settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
""")


def _m2_cockpit(conn: sqlite3.Connection) -> None:
    """Version 0.1: DSM-Felder, geheime Werte, ntfy-Topics und -Nachrichten, GitHub-Konto, Repos und Issues.

    Alles gehört einem Benutzer – jeder sieht nur seine eigenen Topics, Repos und Nachrichten."""
    _run(conn, """
ALTER TABLE users ADD COLUMN admin_via_dsm INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN dsm_synced_at TEXT;

-- Zugangsdaten und Topic-Namen (wie Passwörter behandelt): stehen NIE in einer Sicherung.
-- key z. B. gh_token:<user_id>, ntfy_topic:<topic_id>, ntfy_secret:<topic_id>
CREATE TABLE IF NOT EXISTS secrets (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ntfy_topics (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    server        TEXT NOT NULL DEFAULT 'https://ntfy.sh',
    name          TEXT NOT NULL,                 -- Anzeigename, z. B. „lapa-runner“
    color         TEXT NOT NULL DEFAULT '#2b6cb0',
    auth          TEXT NOT NULL DEFAULT 'none',  -- none | token | basic
    auth_user     TEXT NOT NULL DEFAULT '',
    active        INTEGER NOT NULL DEFAULT 1,
    last_msg_id   TEXT,                          -- für ?since= nach einem Neustart
    status        TEXT NOT NULL DEFAULT '',      -- verbunden | Fehlermeldung
    status_at     TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ntfy_topics_user ON ntfy_topics(user_id);

CREATE TABLE IF NOT EXISTS ntfy_messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id     INTEGER NOT NULL REFERENCES ntfy_topics(id) ON DELETE CASCADE,
    msg_id       TEXT NOT NULL,
    ts           INTEGER NOT NULL,               -- Unix-Zeit von ntfy
    title        TEXT NOT NULL DEFAULT '',
    message      TEXT NOT NULL DEFAULT '',
    priority     INTEGER NOT NULL DEFAULT 3,     -- 1 min … 5 max
    tags         TEXT NOT NULL DEFAULT '[]',
    click        TEXT NOT NULL DEFAULT '',
    attach_url   TEXT NOT NULL DEFAULT '',
    attach_name  TEXT NOT NULL DEFAULT '',
    is_read      INTEGER NOT NULL DEFAULT 0,
    received_at  TEXT NOT NULL,
    UNIQUE (topic_id, msg_id)
);
CREATE INDEX IF NOT EXISTS idx_ntfy_msg_topic ON ntfy_messages(topic_id, ts);

CREATE TABLE IF NOT EXISTS gh_accounts (
    user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    login       TEXT NOT NULL DEFAULT '',
    checked_at  TEXT,
    last_sync   TEXT,
    last_error  TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS gh_repos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    full_name   TEXT NOT NULL COLLATE NOCASE,    -- owner/name
    selected    INTEGER NOT NULL DEFAULT 0,
    manual      INTEGER NOT NULL DEFAULT 0,      -- von Hand hinzugefügt (fremdes Repo)
    private     INTEGER NOT NULL DEFAULT 0,
    can_push    INTEGER NOT NULL DEFAULT 0,      -- darf schließen/Labels setzen
    synced_at   TEXT,                            -- letzter erfolgreicher Abgleich (UTC, für since=)
    error       TEXT NOT NULL DEFAULT '',
    UNIQUE (user_id, full_name)
);

CREATE TABLE IF NOT EXISTS gh_issues (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id     INTEGER NOT NULL REFERENCES gh_repos(id) ON DELETE CASCADE,
    number      INTEGER NOT NULL,
    title       TEXT NOT NULL,
    state       TEXT NOT NULL,                   -- open | closed
    labels      TEXT NOT NULL DEFAULT '[]',      -- [{name, color}]
    author      TEXT NOT NULL DEFAULT '',
    assignees   TEXT NOT NULL DEFAULT '[]',
    comments    INTEGER NOT NULL DEFAULT 0,
    body        TEXT NOT NULL DEFAULT '',
    html_url    TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    closed_at   TEXT,
    seen_at     TEXT,                            -- zuletzt im Cockpit angesehen (NULL = neu)
    UNIQUE (repo_id, number)
);
CREATE INDEX IF NOT EXISTS idx_gh_issues_state ON gh_issues(state, updated_at)
""")


def _m3_actions(conn: sqlite3.Connection) -> None:
    """Version 0.2: Pull Requests, GitHub Actions (Workflows und Läufe), Textbausteine."""
    _run(conn, """
ALTER TABLE gh_issues ADD COLUMN is_pr INTEGER NOT NULL DEFAULT 0;
ALTER TABLE gh_issues ADD COLUMN draft INTEGER NOT NULL DEFAULT 0;
ALTER TABLE gh_repos ADD COLUMN default_branch TEXT NOT NULL DEFAULT '';
ALTER TABLE gh_repos ADD COLUMN actions_error TEXT NOT NULL DEFAULT '';

-- Bisher wurden PRs übersprungen: beim nächsten Abgleich alle offenen Issues und PRs neu holen
UPDATE gh_repos SET synced_at = NULL;

CREATE TABLE IF NOT EXISTS gh_workflows (
    repo_id      INTEGER NOT NULL REFERENCES gh_repos(id) ON DELETE CASCADE,
    workflow_id  INTEGER NOT NULL,
    name         TEXT NOT NULL,
    path         TEXT NOT NULL DEFAULT '',
    state        TEXT NOT NULL DEFAULT 'active',
    PRIMARY KEY (repo_id, workflow_id)
);

CREATE TABLE IF NOT EXISTS gh_runs (
    repo_id      INTEGER NOT NULL REFERENCES gh_repos(id) ON DELETE CASCADE,
    run_id       INTEGER NOT NULL,
    workflow_id  INTEGER NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    run_number   INTEGER NOT NULL DEFAULT 0,
    branch       TEXT NOT NULL DEFAULT '',
    event        TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT '',     -- queued | in_progress | completed …
    conclusion   TEXT NOT NULL DEFAULT '',     -- success | failure | cancelled | skipped …
    actor        TEXT NOT NULL DEFAULT '',
    html_url     TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (repo_id, run_id)
);
CREATE INDEX IF NOT EXISTS idx_gh_runs_wf ON gh_runs(repo_id, workflow_id, created_at);

CREATE TABLE IF NOT EXISTS snippets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_snippets_user ON snippets(user_id)
""")


def _m4_bruecke(conn: sqlite3.Connection) -> None:
    """Version 0.3: GitHub-Ereignisse als ntfy-Push (Brücke), Push pro Repo abschaltbar, Topics „nur senden“."""
    _run(conn, """
-- send_only = 1: nicht abonnieren, nur hinschicken; push = Ereignisse dieses Repos als Push
ALTER TABLE ntfy_topics ADD COLUMN send_only INTEGER NOT NULL DEFAULT 0;
ALTER TABLE gh_repos ADD COLUMN push INTEGER NOT NULL DEFAULT 1;

CREATE TABLE IF NOT EXISTS gh_bridge (
    user_id       INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    enabled       INTEGER NOT NULL DEFAULT 0,
    topic_id      INTEGER REFERENCES ntfy_topics(id) ON DELETE SET NULL,
    ev_issues     INTEGER NOT NULL DEFAULT 1,
    ev_comments   INTEGER NOT NULL DEFAULT 1,
    ev_prs        INTEGER NOT NULL DEFAULT 1,
    ev_runs       INTEGER NOT NULL DEFAULT 1,
    include_own   INTEGER NOT NULL DEFAULT 0,
    last_sent     TEXT,
    last_error    TEXT NOT NULL DEFAULT '',
    sent_count    INTEGER NOT NULL DEFAULT 0,
    pending       TEXT NOT NULL DEFAULT '[]'      -- noch nicht zugestellte Ereignisse (ntfy war nicht erreichbar)
);

-- schon gemeldete Ereignisse (nie doppelt), z. B. i:<repo_id>:<nummer>, c:<kommentar-id>, r:<lauf-id>
CREATE TABLE IF NOT EXISTS bridge_sent (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key      TEXT NOT NULL,
    sent_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
)
""")


MIGRATIONS: Dict[int, Callable[[sqlite3.Connection], None]] = {
    1: _m1_basis,
    2: _m2_cockpit,
    3: _m3_actions,
    4: _m4_bruecke,
}
SCHEMA_VERSION = max(MIGRATIONS)

DEFAULT_SETTINGS = {
    "company_name": "",
    "theme_default": "classic",
    # Öffentliche Adresse (Reverse Proxy) fürs DSM-Fenster; leer = automatisch
    "public_url": "",
    # Anmeldung mit DSM-Konten. DSM-Administratoren kommen per Single Sign-on hinein (Vollzugriff), andere
    # DSM-Benutzer nur, wenn der Admin sie anlegt (oder automatisch anlegen eingeschaltet ist).
    "dsm_login": "1",
    "dsm_auto_create": "0",  # unbekannte (Nicht-Admin-)DSM-Benutzer automatisch anlegen
    "dsm_admins": "1",
    "dsm_url": "http://127.0.0.1:5000",
    # Mailversand (SMTP)
    "smtp_host": "",
    "smtp_port": "587",
    "smtp_security": "starttls",   # starttls | ssl | none
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from": "",
    "smtp_from_name": "Cockpit",
    # Datensicherung: jede Nacht, lokal + optional in einen freigegebenen Ordner
    "backup_enabled": "1",
    "backup_hour": "2",
    "backup_keep_days": "30",
    "backup_dir": "",              # z. B. /volume1/backup/cockpit
    # GitHub: Abgleich der ausgewählten Repos alle n Minuten
    "gh_sync_minutes": "5",
    # ntfy: so viele Nachrichten pro Topic behalten (ältere werden gelöscht)
    "ntfy_keep": "2000",
    # ntfy: Nachrichten nach so vielen Tagen löschen (0 = nie)
    "ntfy_keep_days": "90",
    # Eigener Reverse Proxy im LAN (z. B. Nginx Proxy Manager), dem X-Forwarded-For geglaubt wird
    "trusted_proxies": "",
    # Weboberfläche über unverschlüsseltes http aus dem Netz (nicht DSM-Fenster, nicht https): standardmäßig gesperrt.
    # Die Paketquelle bleibt erreichbar.
    "http_access": "0",
    # Anmeldung im DSM-Fenster (Single Sign-on über app.cgi)
    "dsm_sso": "1",
}


class MigrationError(RuntimeError):
    pass


def migrate(conn: sqlite3.Connection) -> int:
    """Bringt die Datenbank Schritt für Schritt auf SCHEMA_VERSION. Liefert die Ausgangsversion.

    Jeder Schritt läuft in einer eigenen Transaktion und setzt user_version erst am Ende – bricht
    ein Schritt ab, bleibt die Datenbank auf dem letzten vollständigen Stand."""
    start = conn.execute("PRAGMA user_version").fetchone()[0]
    if start > SCHEMA_VERSION:
        raise MigrationError(
            f"Die Datenbank stammt aus einer neueren Version (Schema {start}, diese App kennt {SCHEMA_VERSION}). "
            "Bitte die neueste Version des Pakets installieren.")
    for version in range(start + 1, SCHEMA_VERSION + 1):
        conn.execute("BEGIN IMMEDIATE")
        try:
            MIGRATIONS[version](conn)
            conn.execute(f"PRAGMA user_version = {version}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return start


def connect() -> sqlite3.Connection:
    # Autocommit: jede Änderung ist sofort gespeichert (FastAPI räumt get_db() erst nach dem Senden auf).
    # check_same_thread=False: FastAPI öffnet die Verbindung u. U. in einem anderen Thread als dem des
    # Endpunkts. Jede Verbindung gehört trotzdem nur einem Request.
    conn = sqlite3.connect(str(settings.db_path), timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def get_db() -> Iterator[sqlite3.Connection]:
    """FastAPI-Dependency: eine Verbindung pro Request (Autocommit)."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Legt Datenordner, Schema und (beim ersten Start) den Admin-Zugang an."""
    from .security import hash_password  # vermeidet Import-Zyklus

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        migrate(conn)
        first_start = not conn.execute("SELECT 1 FROM app_settings LIMIT 1").fetchone()
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute("INSERT OR IGNORE INTO app_settings(key, value) VALUES (?, ?)", (key, value))
        if first_start:
            # Werte aus dem Installationsassistenten (nur beim allerersten Start)
            if settings.initial_company.strip():
                set_setting(conn, "company_name", settings.initial_company.strip()[:80])

        if not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            password = settings.initial_admin_password or secrets.token_urlsafe(12)
            conn.execute(
                "INSERT INTO users(username, display_name, password_hash, is_admin, created_at) "
                "VALUES ('admin', 'Administrator', ?, 1, ?)",
                (hash_password(password), now_utc_str()),
            )
            if not settings.initial_admin_password:
                cred_file = settings.data_dir / "ERSTES_ADMIN_PASSWORT.txt"
                cred_file.write_text(
                    "Benutzer: admin\nPasswort: " + password + "\n\n"
                    "Bitte nach dem ersten Login ändern und diese Datei löschen.\n",
                    encoding="utf-8",
                )
                print(f"[cockpit] Admin angelegt, Passwort steht in {cred_file}", flush=True)
    finally:
        conn.close()


def get_setting(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else DEFAULT_SETTINGS.get(key, "")


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO app_settings(key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def audit(conn: sqlite3.Connection, actor_id, action: str, target: str = "", details: str = "") -> None:
    """Eintrag ins Änderungsprotokoll. Einträge werden nie geändert oder gelöscht."""
    conn.execute(
        "INSERT INTO audit_log(ts, actor_id, action, target, details) VALUES (?, ?, ?, ?, ?)",
        (now_utc_str(), actor_id, action, target or "", (details or "")[:2000]),
    )
