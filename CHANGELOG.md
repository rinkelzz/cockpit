# Änderungen

Alle nennenswerten Änderungen an diesem Projekt. Versionen nach [Semantic Versioning](https://semver.org/lang/de/).

## [0.5.1] – 2026-12-06

### Behoben
- Fehlermeldungen beim Versand (z. B. Testmail, ntfy, GitHub) kamen nur als „Fehler 502“ an: der Webserver von DSM ersetzt
  5xx-Antworten durch eine eigene Seite. Solche Fehler kommen jetzt als 400 mit dem echten Grund
  (z. B. „Anmeldung am Mailserver fehlgeschlagen“).

## [0.5.0] – 2026-12-05

### Neu
- **🐞 Problem melden**: öffnet ein GitHub-Issue, in dem App-, DSM- und Python-Version sowie das Design schon
  eingetragen sind. Neue Issue-Vorlagen „Fehler melden“ und „Idee oder Wunsch“ mit Hinweis, keine persönlichen
  Daten einzutragen; Kunden werden aufs Support-Portal verwiesen.

### Behoben
- `opentelemetry-api` 1.46 (kommt mit neuem FastAPI) brach jede Anfrage – wird über `constraints.txt` ausgeschlossen.

## [0.4.0] – 2026-12-03

### Neu
- **Erreichbarkeit** unter *Verwaltung → System*: „Direkt im Netzwerk erreichbar (`http://NAS:8830`)“ lässt sich
  abschalten. Dann geht es nur noch über das DSM-Fenster und den Reverse Proxy von DSM mit `https://` – Passwörter
  (auch die von DSM-Konten) laufen nie unverschlüsselt durchs Heimnetz. Die App startet nach dem Umschalten selbst neu.
  Neue Installationen sind nur noch über die NAS selbst erreichbar; bestehende bleiben wie bisher erreichbar,
  Admins sehen dann einen gelben Hinweis.

### Sicherheit
- **Schutz vor Clickjacking:** Seiten und API-Antworten dürfen nur noch von der App selbst in einen Rahmen geladen
  werden (`frame-ancestors 'self'`, `X-Frame-Options`). Das DSM-Fenster läuft über `app.cgi` und ist nicht betroffen.
- **DSM-Fenster (`app.cgi`):** ändernde Anfragen von fremden Webseiten (`Sec-Fetch-Site`/`Origin`) werden abgelehnt –
  zusätzlich zum CSRF-Schutz (SynoToken) von DSM.

## [0.3.1] – 2026-12-03

### Neu
- **Zentrale Paketquelle `https://paket.lapalutschi.de`** – jedes Release landet zusätzlich dort (per FTPS aus GitHub
  Actions). Eine Quelle für alle Lapalutschi-Apps: Im Paket-Zentrum sind sie unter *Community* zu sehen und
  lassen sich dort auch neu installieren. Der Hinweis unter *Updates* empfiehlt jetzt diese Quelle; die
  eingebaute Paketquelle `http://127.0.0.1:8830/spk` bleibt als Variante ohne Internet erhalten.

## [0.3.0] – 2026-11-23

### Neu
- **GitHub-Meldungen aufs Handy:** neue Issues, Pull Requests, Kommentare und fehlgeschlagene Actions als ntfy-Push.
  - „Eigenes Topic anlegen“ erzeugt ein Topic `cockpit-github-…` mit langem Zufallsnamen (nur senden, das Cockpit
    abonniert es nicht) und zeigt eine Kurzanleitung zum Abonnieren in der ntfy-App. Ein vorhandenes Topic geht auch.
  - Eigene Issues, PRs und Kommentare lösen keinen Push aus (abschaltbar). Rote Workflows kommen immer.
  - Ereignisarten einzeln schaltbar, jedes Repo stumm schaltbar (🔔/🔕).
  - Jedes Ereignis nur einmal. Mehr als 6 auf einmal kommen als Sammelmeldung. Ist ntfy nicht erreichbar, wartet die
    Meldung und geht beim nächsten Abgleich raus.
  - Senden per JSON, damit Umlaute und Emojis in Titeln funktionieren. Mit Link zum Issue, Kommentar oder Log.
- **Aufbewahrung:** ntfy-Nachrichten werden nach einer einstellbaren Zahl von Tagen gelöscht (Standard 90,
  0 = nie, Verwaltung → Einstellungen), zusätzlich wie bisher höchstens 2000 pro Topic.
- Topic-Namen lassen sich für den eigenen Benutzer im Klartext anzeigen (mit Eintrag im Änderungsprotokoll).

## [0.2.0] – 2026-11-23

### Neu
- **Pull Requests** erscheinen bei den Issues (⑂ PR / ⑂ Entwurf), mit Filter „Issues & PRs / nur Issues / nur PRs“.
  Kommentieren, Schließen und Labels gehen wie bei Issues. Beim ersten Abgleich nach dem Update holt das Cockpit
  einmal alle offenen Issues und PRs neu.
- **GitHub Actions:** Neuer Reiter 🚦 Actions mit den Workflows jedes Repos, ihrem letzten Lauf und den letzten
  Läufen (Link zum Log). Fehlgeschlagene Workflows stehen auf der Übersicht und am Reiter. Laufende Läufe werden alle
  10 Sekunden aktualisiert.
- **Workflow per Klick starten** („Run workflow“ auf dem Standard-Branch), z. B. den Release-Workflow. Braucht das
  Token-Recht „Actions: Read and write“ und `on: workflow_dispatch` im Workflow, sonst kommt eine verständliche Meldung.
- **Textbausteine** für Antworten mit Platzhaltern `{autor}`, `{nummer}`, `{titel}`, `{repo}`, `{ich}`, pro Benutzer.
- **Suche über alles** in der Kopfzeile (Taste `/`): ntfy-Nachrichten, Issues und PRs, auch nach `#Nummer`.
- **Browser-Benachrichtigungen** pro Gerät: neue ntfy-Nachrichten ab einer wählbaren Priorität, neue oder geänderte
  Issues/PRs, fehlgeschlagene Läufe. Nur über https, solange das Cockpit offen ist.

### Hinweis
- Für PRs und Actions braucht der GitHub-Token zusätzlich **Pull requests** und **Actions** („Read and write“).
  Ohne Actions-Recht fehlt nur der Reiter Actions, die Issues laufen normal weiter.

## [0.1.0] – 2026-11-22

Erste Version.

### Neu
- **ntfy-Nachrichten empfangen:** Topics auf ntfy.sh oder einem eigenen ntfy-Server abonnieren, ohne Anmeldung, mit
  Access-Token oder mit Benutzer + Passwort. Im Hintergrund bleibt pro Topic eine Verbindung offen. Nach einem Neustart
  wird nachgeholt, was der Server noch hat. Nachrichten bleiben im Cockpit gespeichert (die letzten 2000 pro Topic).
  Priorität, Tags, Klick-Links und Anhänge werden angezeigt. Dazu Filter, Suche, gelesen/ungelesen, Löschen,
  Testnachricht und ein Hinweis bei leicht zu erratenden Topic-Namen.
- **GitHub-Issues:** Fine-grained Token pro Benutzer, Repos anhaken (eigene, Organisationen, als Mitarbeiter) oder
  beliebige öffentliche Repos per `besitzer/name` hinzufügen. Abgleich alle 5 Minuten über die REST-API (nur
  Änderungen, ohne Pull Requests). Liste mit Filtern und Markierung für neue oder geänderte Issues.
- **Aktionen an Issues:** kommentieren, „Kommentieren & schließen“, schließen (erledigt / nicht geplant), wieder
  öffnen, Labels setzen. Schließen und Labels nur bei Schreibrechten am Repo.
- **Übersicht** mit Kacheln, neuesten Nachrichten und offenen Issues pro Repo. Sie aktualisiert sich von selbst, und
  die Reiter zeigen die Zahl des Ungelesenen.
- **Mehrere Benutzer:** Jeder hat eigene Topics, eigenen Token und eigene Repo-Auswahl. Auch Administratoren sehen
  fremde Daten nicht.
- **Fundament** aus Ordner-Regal: DSM-Fenster mit Single Sign-on, Anmeldung mit DSM-Konto (auch 2FA) oder eigenem
  Konto, vier Designs, Name und Logo, nächtliche Datensicherung, Updates über das Paket-Zentrum, Änderungsprotokoll,
  SMTP, änderbarer Port (Standard 8830).

### Sicherheit
- GitHub-Tokens, ntfy-Topic-Namen und -Zugangsdaten werden wie Passwörter behandelt: Sie stehen nicht in Sicherungen
  und gehen nie zurück an die Oberfläche (nur verdeckte Vorschau). ntfy-Server ohne Ziele auf der NAS selbst und ohne
  Weiterleitungen. Inhalte aus ntfy und GitHub werden nur als Text angezeigt.

[0.5.1]: https://github.com/rinkelzz/cockpit/releases/tag/v0.5.1
[0.5.0]: https://github.com/rinkelzz/cockpit/releases/tag/v0.5.0
[0.4.0]: https://github.com/rinkelzz/cockpit/releases/tag/v0.4.0
[0.3.1]: https://github.com/rinkelzz/cockpit/releases/tag/v0.3.1
[0.3.0]: https://github.com/rinkelzz/cockpit/releases/tag/v0.3.0
[0.2.0]: https://github.com/rinkelzz/cockpit/releases/tag/v0.2.0
[0.1.0]: https://github.com/rinkelzz/cockpit/releases/tag/v0.1.0
