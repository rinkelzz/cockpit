"""Hintergrund-Aufgaben: GitHub-Abgleich, ntfy-Verbindungen prüfen, Datensicherung und Update-Prüfung.

Ein Thread, der jede Minute nachsieht, ob etwas fällig ist. Fehler werden protokolliert,
stoppen aber nie die App.
"""
import threading
from typing import Optional

from .config import settings

_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def run_once() -> None:
    from .db import connect
    try:
        from . import github
        conn = connect()
        try:
            for r in github.sync_due(conn):
                if r["errors"]:
                    print(f"[cockpit] GitHub-Abgleich: {r['errors']}", flush=True)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[cockpit] GitHub-Abgleich FEHLER: {e}", flush=True)
    try:
        from . import ntfy
        ntfy.sync_listeners()  # abgebrochene Verbindungen wieder aufnehmen
        conn = connect()
        try:
            ntfy.prune(conn)
            from . import bridge
            bridge.prune(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[cockpit] ntfy FEHLER: {e}", flush=True)
    try:
        from . import backup
        b = backup.run_due()
        if b:
            print(f"[cockpit] Sicherung {b['name']} erstellt"
                  + (f" – Ordner: {b['shared_error']}" if b["shared_error"] else ""), flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[cockpit] Datensicherung FEHLER: {e}", flush=True)
    if settings.update_check:
        try:
            from . import updates  # neue Version auf GitHub? (höchstens alle 30 Minuten)
            st = updates.check()
            if st["error"]:
                print(f"[cockpit] Update-Prüfung: {st['error']}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[cockpit] Update-Prüfung FEHLER: {e}", flush=True)


def _loop(interval: float) -> None:
    if _stop.wait(60):  # nach dem Start kurz warten
        return
    while not _stop.is_set():
        run_once()
        _stop.wait(interval)


def start(interval: float = 60) -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(interval,), name="cockpit-zeitplan", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
