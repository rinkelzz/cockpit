"""Screenshots für README (Playwright). Vorher: tools/demo.py und App auf Port 8831 starten.

Aufruf:  python tools/screenshots.py [ausgabeordner]
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8831/"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots")
OUT.mkdir(parents=True, exist_ok=True)
errors = []

with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 1320, "height": 820})
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.goto(BASE)
    pg.fill("#lu", "tim"); pg.fill("#lp", "demo-passwort"); pg.click("#loginBtn")
    pg.wait_for_selector("#startMain .kpis")
    pg.wait_for_timeout(400)
    pg.screenshot(path=str(OUT / "uebersicht.png"))
    pg.click('#tabs [data-tab="ntfy"]'); pg.wait_for_selector("#nList .msg"); pg.wait_for_timeout(300)
    pg.screenshot(path=str(OUT / "ntfy.png"))
    pg.click('#tabs [data-tab="issues"]'); pg.wait_for_selector("#iList .irow")
    pg.click("#iList .irow >> nth=0"); pg.wait_for_selector("#dBody"); pg.wait_for_timeout(300)
    pg.screenshot(path=str(OUT / "issues.png"))
    pg.select_option("#dSnip", index=1); pg.wait_for_timeout(200)
    pg.screenshot(path=str(OUT / "textbaustein.png"))
    pg.click('#tabs [data-tab="actions"]'); pg.wait_for_selector("#actionsMain .wfrow"); pg.wait_for_timeout(300)
    pg.screenshot(path=str(OUT / "actions.png"))
    pg.fill("#gq", "export"); pg.wait_for_selector("#gres button"); pg.wait_for_timeout(300)
    pg.screenshot(path=str(OUT / "suche.png"))
    pg.keyboard.press("Escape")
    pg.click('#tabs [data-tab="quellen"]'); pg.wait_for_selector("#quellenMain .trow"); pg.wait_for_timeout(300)
    pg.screenshot(path=str(OUT / "verbindungen.png"))
    pg.click("#brReveal"); pg.wait_for_timeout(300)
    pg.locator("#bridgeCard").screenshot(path=str(OUT / "github-meldungen.png"))
    pg.click("#tNew"); pg.wait_for_timeout(200)
    pg.screenshot(path=str(OUT / "topic-neu.png"))
    m = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    m.on("pageerror", lambda e: errors.append(str(e)))
    m.goto(BASE + "#ntfy")
    m.fill("#lu", "tim"); m.fill("#lp", "demo-passwort"); m.click("#loginBtn")
    m.wait_for_selector("#nList .msg"); m.wait_for_timeout(300)
    m.screenshot(path=str(OUT / "handy.png"))
    b.close()
print("Fehler im Browser:", errors or "keine")
