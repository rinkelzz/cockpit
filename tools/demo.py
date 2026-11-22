"""Beispieldaten fürs Ausprobieren und für die Screenshots (nicht Teil des Pakets).

Aufruf:  CKP_DATA_DIR=/tmp/ckdemo python tools/demo.py
Legt einen Benutzer „tim“ (Passwort demo-passwort) mit Topic, Nachrichten, Repos und Issues an.
Keine echten Tokens oder Topic-Namen.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import secretstore  # noqa: E402
from app.db import connect, init_db, set_setting  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.timeutil import now_utc, to_utc_str  # noqa: E402
from datetime import timedelta  # noqa: E402

init_db()
c = connect()
now = int(time.time())
set_setting(c, "company_name", "Rinkel Digital")
c.execute("INSERT OR IGNORE INTO users(username, display_name, password_hash, is_admin, created_at) VALUES ('tim','Tim',?,1,?)",
          (hash_password("demo-passwort"), to_utc_str(now_utc())))
uid = c.execute("SELECT id FROM users WHERE username='tim'").fetchone()[0]
c.execute("INSERT INTO ntfy_topics(user_id, server, name, color, status, status_at, last_msg_id, created_at) "
          "VALUES (?, 'https://ntfy.sh', 'lapa-runner', '#2b6cb0', 'verbunden', ?, 'd9', ?)", (uid, to_utc_str(now_utc()), to_utc_str(now_utc())))
tid = c.execute("SELECT max(id) FROM ntfy_topics").fetchone()[0]
secretstore.put(c, f"ntfy_topic:{tid}", "lapa-runner-beispiel7x2k9q")
c.execute("INSERT INTO ntfy_topics(user_id, server, name, color, status, status_at, created_at) "
          "VALUES (?, 'https://ntfy.sh', 'NAS', '#15803d', 'verbunden', ?, ?)", (uid, to_utc_str(now_utc()), to_utc_str(now_utc())))
tid2 = c.execute("SELECT max(id) FROM ntfy_topics").fetchone()[0]
secretstore.put(c, f"ntfy_topic:{tid2}", "nas-meldungen-q8w3e5r7t1")
msgs = [
    (tid, 60 * 8, "⚠ Sicherung fehlgeschlagen", "Backup von lapalutschi.de konnte nicht hochgeladen werden (Timeout).", 5, ["backup"], ""),
    (tid, 60 * 105, "Neuer Kommentar auf lapalutschi.de", "„Läuft die Zeiterfassung auch auf einer DS220+?“ – von Markus", 4, ["kommentar"], "https://lapalutschi.de/"),
    (tid, 60 * 260, "Beitrag veröffentlicht", "„Synology Ordner-Regal vorgestellt“ ist online.", 3, ["wordpress"], "https://lapalutschi.de/"),
    (tid2, 60 * 300, "Hyper Backup fertig", "Aufgabe „Fotos → USB“ erfolgreich abgeschlossen (12,4 GB).", 2, ["nas"], ""),
    (tid, 60 * 261, "X-Post erstellt", "Tweet zum neuen Beitrag ist raus.", 3, ["x"], ""),
    (tid, 60 * 60 * 20, "Nächtlicher Lauf fertig", "3 Beiträge geprüft, keine Fehler.", 2, [], ""),
]
for i, (t, age, title, msg, prio, tags, click) in enumerate(msgs):
    c.execute("INSERT INTO ntfy_messages(topic_id, msg_id, ts, title, message, priority, tags, click, is_read, received_at) "
              "VALUES (?,?,?,?,?,?,?,?,?,?)", (t, f"d{i}", now - age, title, msg, prio, json.dumps(tags), click, 1 if i >= 4 else 0,
                                               to_utc_str(now_utc())))
c.execute("INSERT INTO gh_accounts(user_id, login, checked_at, last_sync) VALUES (?, 'rinkelzz', ?, ?)",
          (uid, to_utc_str(now_utc()), to_utc_str(now_utc() - timedelta(minutes=2))))
secretstore.put(c, f"gh_token:{uid}", "github_pat_11BEISPIEL0000000000000000demo")
repos = ["rinkelzz/zeiterfassung", "rinkelzz/zeitmanagement", "rinkelzz/it-doku", "rinkelzz/ordner-regal", "rinkelzz/foto-globus", "rinkelzz/cockpit"]
rid = {}
for r in repos:
    c.execute("INSERT INTO gh_repos(user_id, full_name, selected, can_push, synced_at) VALUES (?,?,?,1,?)",
              (uid, r, 0 if r.endswith("cockpit") else 1, to_utc_str(now_utc())))
    rid[r] = c.execute("SELECT max(id) FROM gh_repos").fetchone()[0]
L = {"bug": {"name": "bug", "color": "d73a4a"}, "enh": {"name": "enhancement", "color": "a2eeef"}, "q": {"name": "question", "color": "d876e3"}}
issues = [
    ("rinkelzz/zeiterfassung", 48, "Ruhezeit-Warnung bei 24-Stunden-Diensten", ["enh"], "ralfmehner-collab", 4, 2, None,
     "Bei 24-Std.-Diensten auf der Wache kommt die Ruhezeit-Warnung jedes Mal, obwohl Bereitschaft dazwischen liegt. Kann man Bereitschaft als eigene Art markieren?"),
    ("rinkelzz/zeiterfassung", 47, "Export bricht bei Umlauten im Namen ab", ["bug"], "denberg92", 2, 5, None, "CSV-Export mit „Jürgen Müller“ → Fehler 500."),
    ("rinkelzz/zeitmanagement", 21, "Ticket per Mail landet im falschen Projekt", ["bug"], "rinkelzz", 1, 26, "seen", "Absender-Domain passt zu zwei Projekten."),
    ("rinkelzz/it-doku", 12, "Agent für macOS 15?", ["q"], "itnerd77", 3, 70, "seen", "Läuft der Agent schon auf Sequoia?"),
    ("rinkelzz/ordner-regal", 5, "Ordner nach Datum sortieren", ["enh"], "anna-k", 0, 120, "seen", "Im Regal wäre eine Sortierung nach Datum praktisch."),
    ("rinkelzz/zeiterfassung", 44, "Kiosk-Modus: Uhrzeit größer anzeigen", ["enh"], "ralfmehner-collab", 1, 150, "seen", ""),
]
for repo, n, title, labels, author, com, hrs, seen, body in issues:
    upd = to_utc_str(now_utc() - timedelta(hours=hrs))
    c.execute("INSERT INTO gh_issues(repo_id, number, title, state, labels, author, comments, body, html_url, created_at, updated_at, seen_at) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (rid[repo], n, title, "open", json.dumps([L[x] for x in labels]), author, com, body,
               f"https://github.com/{repo}/issues/{n}", to_utc_str(now_utc() - timedelta(hours=hrs + 30)), upd,
               upd if seen else None))
# 0.2: Pull Requests, Actions, Textbausteine
for repo, n, title, draft, hrs in [("rinkelzz/zeiterfassung", 49, "Bereitschaft als eigene Buchungsart", 0, 1),
                                   ("rinkelzz/it-doku", 13, "Agent: Unterstützung für macOS 15", 1, 30)]:
    upd = to_utc_str(now_utc() - timedelta(hours=hrs))
    c.execute("INSERT INTO gh_issues(repo_id, number, title, state, labels, author, comments, body, html_url, created_at, updated_at, "
              "seen_at, is_pr, draft) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
              (rid[repo], n, title, "open", "[]", "rinkelzz", 0, "", f"https://github.com/{repo}/pull/{n}", upd, upd, upd, draft))
c.execute("UPDATE gh_repos SET default_branch = 'main'")
run_no = 40
for repo in repos[:5]:
    c.execute("INSERT INTO gh_workflows(repo_id, workflow_id, name, path, state) VALUES (?, ?, 'Tests', '.github/workflows/ci.yml', 'active')",
              (rid[repo], rid[repo] * 10 + 1))
    c.execute("INSERT INTO gh_workflows(repo_id, workflow_id, name, path, state) VALUES (?, ?, 'Release', '.github/workflows/release.yml', 'active')",
              (rid[repo], rid[repo] * 10 + 2))
    for k, (wf, status, concl, hrs) in enumerate([(1, "completed", "failure" if repo.endswith("zeitmanagement") else "success", 3),
                                                   (2, "completed", "success", 26),
                                                   (1, "in_progress" if repo.endswith("zeiterfassung") else "completed", "" if repo.endswith("zeiterfassung") else "success", 0.05 if repo.endswith("zeiterfassung") else 30)]):
        run_no += 1
        t = to_utc_str(now_utc() - timedelta(hours=hrs))
        c.execute("INSERT INTO gh_runs(repo_id, run_id, workflow_id, name, run_number, branch, event, status, conclusion, actor, html_url, "
                  "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (rid[repo], 5000 + run_no, rid[repo] * 10 + wf, "Tests" if wf == 1 else "Release", run_no, "main",
                   "push" if wf == 1 else "workflow_dispatch", status, concl, "rinkelzz",
                   f"https://github.com/{repo}/actions/runs/{5000 + run_no}", t, t))
for title, body in [("Danke + nächste Version", "Danke {autor} für den Hinweis! Ist in der nächsten Version drin – ich melde mich hier, sobald das Update im Paket-Zentrum ist."),
                    ("Bitte Protokoll schicken", "Hallo {autor}, kannst du mir das Protokoll schicken? Paket-Zentrum → Cockpit → Protokoll. Danke!")]:
    c.execute("INSERT INTO snippets(user_id, title, body, created_at) VALUES (?, ?, ?, ?)", (uid, title, body, to_utc_str(now_utc())))
# 0.3: GitHub-Meldungen aufs Handy
c.execute("INSERT INTO ntfy_topics(user_id, server, name, color, send_only, created_at) VALUES (?, 'https://ntfy.sh', 'GitHub-Meldungen', '#8250df', 1, ?)",
          (uid, to_utc_str(now_utc())))
gtid = c.execute("SELECT max(id) FROM ntfy_topics").fetchone()[0]
secretstore.put(c, f"ntfy_topic:{gtid}", "cockpit-github-0beispiel0demo0")
c.execute("INSERT INTO gh_bridge(user_id, enabled, topic_id, last_sent, sent_count) VALUES (?, 1, ?, ?, 17)",
          (uid, gtid, to_utc_str(now_utc() - timedelta(minutes=42))))
c.execute("UPDATE gh_repos SET push = 0 WHERE full_name = 'rinkelzz/foto-globus'")
c.close()
print("Demo-Daten angelegt: tim / demo-passwort")
