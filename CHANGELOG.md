# Änderungen

Alle nennenswerten Änderungen an diesem Projekt. Versionen nach [Semantic Versioning](https://semver.org/lang/de/).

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

[0.1.0]: https://github.com/rinkelzz/cockpit/releases/tag/v0.1.0
