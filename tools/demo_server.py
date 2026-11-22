"""Demo-Server für Screenshots: wie die App, aber GitHub antwortet mit Beispieldaten (keine echten Aufrufe).

Aufruf:  CKP_DATA_DIR=/tmp/ckdemo CKP_SCHEDULER=0 CKP_UPDATE_CHECK=0 CKP_HTTP_ACCESS=1 python tools/demo_server.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402

from app import github  # noqa: E402
from app.main import app  # noqa: E402

COMMENTS = [
    {"user": {"login": "rinkelzz"}, "body": "Danke Ralf! Ich schaue mir an, ob man Bereitschaft als eigene Art markieren kann.",
     "created_at": "2026-11-21T18:10:00Z"},
    {"user": {"login": "ralfmehner-collab"}, "body": "Super, bei uns wären das die Nächte von Freitag auf Samstag.",
     "created_at": "2026-11-22T07:45:00Z"},
]


def fake(url, method="GET", headers=None, payload=None, timeout=20):
    if url.endswith("/labels?per_page=100"):
        return 200, {}, [{"name": "bug", "color": "d73a4a"}, {"name": "enhancement", "color": "a2eeef"},
                         {"name": "question", "color": "d876e3"}, {"name": "wontfix", "color": "ffffff"}]
    if "/comments" in url:
        return 200, {}, COMMENTS
    return 200, {}, []


github.request_json = fake
uvicorn.run(app, host="127.0.0.1", port=8831)
