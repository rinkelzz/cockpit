# Sicherheit

Bitte Sicherheitslücken **nicht** als öffentliches Issue melden, sondern über
[GitHub → Security → Report a vulnerability](https://github.com/rinkelzz/cockpit/security/advisories/new).
Ich melde mich so schnell wie möglich.

Unterstützt wird jeweils die neueste Version unter [Releases](https://github.com/rinkelzz/cockpit/releases).

## Was die App selbst absichert

- **Passwörter** werden mit PBKDF2-SHA256 (200 000 Runden, eigenes Salz) gespeichert, Sitzungen nur als
  SHA-256-Hash. Beim Passwortwechsel und beim Deaktivieren eines Benutzers enden alle seine Sitzungen.
- **Login-Sperre:** 5 Fehlversuche pro Benutzername und Adresse, 10 pro Benutzername insgesamt und 30 pro Adresse
  (gleich welcher Name) – jeweils 15 Minuten. Die Tabelle ist in der Größe begrenzt (50 000 Einträge), Abgelaufenes
  wird regelmäßig entfernt, und bloßes Nachsehen legt keine Einträge an.
- **Kein http aus dem Netz (Standard):** Die Weboberfläche gibt es nur über das DSM-Fenster, über die NAS selbst
  (DSM-Reverse-Proxy) und über https (auch über einen eingetragenen eigenen Reverse Proxy). Direkte http-Zugriffe aus
  dem Netz bekommen eine Hinweisseite; nur Paketquelle und Statuscheck bleiben erreichbar.
  Einschaltbar unter Verwaltung → System → Zugriff bzw. `CKP_HTTP_ACCESS=1`. Die App lauscht weiter auf allen
  Schnittstellen (`CKP_HOST=0.0.0.0`), damit ein Reverse Proxy auf einem anderen Gerät sie erreicht; wer das nicht
  braucht, setzt `CKP_HOST=127.0.0.1` in der Paketkonfiguration.
- **CSRF:** Änderungen per Login-Cookie werden nur von der eigenen Seite angenommen (`Sec-Fetch-Site`
  bzw. `Origin`/`Referer`). Läuft die App hinter einem Proxy, der den `Host`-Header umschreibt, die
  **Öffentliche Adresse** in den Einstellungen eintragen.
- **DSM-Konten:** Per Single Sign-on kommen standardmäßig nur DSM-Administratoren und vom Admin angelegte Benutzer
  hinein. Unbekannte DSM-Konten werden nicht automatisch angelegt (einschaltbar; sie bekommen dann ein leeres eigenes Cockpit).
  Ob jemand DSM-Administrator ist, prüft die App selbst (Gruppe `administrators`) – ein mitgeschickter Header zählt
  nicht. Verwaltungsrechte, die nur aus DSM kamen, werden wieder entzogen, sobald die Person kein DSM-Administrator mehr
  ist oder „DSM-Administratoren bekommen die Verwaltung“ ausgeschaltet wird; von Hand vergebene bleiben.
- **DSM-Passwortprüfung** nur gegen die DSM-Anmeldung der NAS selbst: `http://127.0.0.1:5000` oder
  `https://127.0.0.1:5001` (andere Ports nur per `CKP_DSM_PORTS` in der Paketkonfiguration, nicht über die Oberfläche),
  ohne Proxy-Umgebungsvariablen und ohne Weiterleitungen. DSM-Passwörter verlassen die NAS nie und gehen an keinen
  anderen Dienst. Bei https über Loopback wird das Zertifikat nicht geprüft (DSM nutzt dort meist ein nicht auf
  127.0.0.1 ausgestelltes Zertifikat); die Verbindung verlässt die NAS nicht.
- **Single Sign-on im DSM-Fenster:** Der Schlüssel (`.proxy_secret` im Paketordner) wird nur von
  Verbindungen über 127.0.0.1 ohne `X-Forwarded-For` angenommen, also nur von `app.cgi` auf der NAS selbst.
  Er wird bei jedem Start neu erzeugt. `app.cgi` läuft als Paketbenutzer (auf einer NAS mit DSM 7 geprüft), die
  Datei ist deshalb nur für ihn lesbar (Modus 0600). Lässt sich das nicht setzen, bleibt sie für alle lokalen Benutzer
  der NAS lesbar – die Verwaltung zeigt dann einen Hinweis.
  **Restrisiko:** Wer auf der NAS Programme als Paketbenutzer oder root ausführen kann, kann den Schlüssel
  lesen und sich als beliebiger DSM-Benutzer ausgeben. Wer das ausschließen will, schaltet unter
  Verwaltung → System die **Anmeldung im DSM-Fenster** aus; der Schlüssel wird dann gelöscht und nicht mehr angenommen.
- **Echte Absenderadresse** (`X-Forwarded-For`) wird nur übernommen, wenn die Anfrage vom Reverse Proxy
  auf derselben NAS (127.0.0.1) kommt oder von einem Proxy, der unter **Verwaltung → System → Eigener Reverse Proxy**
  (bzw. `CKP_TRUSTED_PROXIES`) eingetragen ist. Bei einer Kette zählt von rechts die erste Adresse, die selbst kein
  eingetragener Proxy ist; Einträge, die ein Client selbst mitschickt, bleiben wirkungslos. Netze weiter als /16
  werden nicht angenommen. Ist ein Proxy auf einem anderen Gerät **nicht** eingetragen, sieht die App nur dessen
  Adresse: die Login-Sperre trifft dann alle gemeinsam, und die Paketquelle hält Zugriffe übers Internet für
  lokal.
- **Keine Zugangsdaten in Sicherungen:** SMTP-Passwort, GitHub-Tokens, ntfy-Topic-Namen und -Zugangsdaten werden vor
  dem Sichern entfernt (inklusive `VACUUM`, damit sie auch nicht in freien Seiten der Datei stehen). Browser-Sitzungen ebenso.
- **CSV-Exporte** entschärfen Zellen, die mit `=`, `+`, `-`, `@`, Tab oder CR beginnen (Formel-Injection).
- **Paketquelle** (`/spk`) nur aus dem lokalen Netz erreichbar.

## ntfy und GitHub

- **Jeder nur seins:** ntfy-Topics, Nachrichten, GitHub-Token, Repo-Auswahl und Issues gehören einem Benutzer. Jede
  Schnittstelle prüft das (auch für Administratoren) – fremde Topics, Nachrichten und Issues gibt es nicht einmal als
  „nicht erlaubt“, sondern nur als „nicht gefunden“.
- **Tokens und Topic-Namen wie Passwörter:** Sie liegen in einer eigenen Tabelle, die vor jeder Sicherung geleert wird
  (mit `VACUUM`, damit nichts in freien Seiten übrig bleibt). Die Oberfläche bekommt sie nie zurück, nur eine verdeckte
  Vorschau (z. B. `lapa…31e`). Im Änderungsprotokoll stehen sie nie. Beim Wiederherstellen auf derselben NAS bleiben die
  aktuellen erhalten. Liegen sie danach ohne passenden Datensatz herum, werden sie gelöscht.
- **Nur REST, nur api.github.com:** Alle GitHub-Aufrufe gehen an die feste Adresse `https://api.github.com` mit dem Token
  des jeweiligen Benutzers. Empfohlen ist ein **Fine-grained Token** nur mit „Issues: Read and write“ (und dem
  automatischen „Metadata: Read“), beschränkt auf die nötigen Repos.
- **Workflows starten (ab 0.2):** nur in Repos, die der Benutzer selbst ausgewählt hat, nur bekannte Workflows dieses Repos,
  nur auf dem Standard-Branch (oder einem geprüften Branch-Namen ohne `..`). Jeder Start steht im Änderungsprotokoll. GitHub
  prüft zusätzlich, ob der Token „Actions: Read and write“ hat und ob der Workflow `workflow_dispatch` erlaubt.
- **GitHub-Meldungen aufs Handy (ab 0.3):** Das eigene Topic bekommt einen langen Zufallsnamen (16 Hex-Zeichen,
  `secrets.token_hex`). Den Namen im Klartext sieht nur der Besitzer, und nur auf Knopfdruck. Das steht im
  Änderungsprotokoll. Die Meldungen enthalten Titel, Autor und einen Auszug (höchstens 400 Zeichen) von Issues und
  Kommentaren, **auch aus privaten Repos**. Wer private Repos meldet, sollte statt ntfy.sh einen eigenen ntfy-Server mit
  Anmeldung nehmen oder diese Repos stumm schalten.
- **Browser-Benachrichtigungen** zeigt nur der Browser des angemeldeten Benutzers, aus den Daten, die er ohnehin sieht.
  Es gibt keinen Push-Dienst, nichts verlässt die NAS.
- **ntfy-Server:** Nur `http://` und `https://`, keine Zugangsdaten in der Adresse, **keine Ziele auf der NAS selbst**
  (`localhost`, `127.0.0.0/8`, `::1`). Weiterleitungen werden nicht befolgt, damit ein Server Token oder Passwort nicht an
  eine andere Adresse umleiten kann. Ein ntfy-Server im LAN ist erlaubt. Jeder angemeldete Benutzer kann damit Anfragen
  von der NAS an Adressen im LAN auslösen. Er sieht aber nur „verbunden“ oder einen Fehlerstatus, nie die Antwort.
- **Inhalte aus ntfy und GitHub** werden in der Oberfläche immer als Text dargestellt (kein HTML, kein Markdown-Rendering).
  Klick-Links und Anhänge werden nur übernommen, wenn sie mit `http://` oder `https://` beginnen, und öffnen sich mit
  `rel="noopener noreferrer"`. Längen sind begrenzt (Titel 300, Text 8000 Zeichen, 10 Tags).
- **Öffentliche ntfy-Server:** Topics auf ntfy.sh sind durch nichts geschützt als den Namen. Das Cockpit warnt bei kurzen
  oder leicht zu erratenden Namen. Wer vertrauliche Meldungen verschickt, nimmt einen eigenen Server mit Anmeldung.

## Hinweise für den Betrieb

- Ein **VPN** zur NAS ist meist besser als eine öffentliche Adresse. Wenn
  doch von außen, dann nur per **HTTPS** (Reverse Proxy von DSM mit Zertifikat), nie den Port (Standard 8830)
  direkt. Bei Zugriff per `http://` aus dem Internet zeigt die App eine Warnung.
- **Verwaltung** nur an Personen geben, die sie wirklich brauchen. DSM-Administratoren haben sie standardmäßig –
  unter Verwaltung → Einstellungen abschaltbar. Fremde Tokens und Nachrichten sehen auch Administratoren nicht.
- GitHub-Tokens mit **Ablaufdatum** anlegen und nur die nötigen Rechte vergeben.
- Updates kommen aus den GitHub-Releases dieses Repos. Sie sind nicht zusätzlich signiert – geschützt
  sind sie durch HTTPS und das (per Zwei-Faktor gesicherte) GitHub-Konto des Maintainers.
- Das SMTP-Passwort liegt in der Datenbank der App (`/var/packages/cockpit/var/`), lesbar nur für
  den Paketbenutzer. Am besten ein eigenes Mail-Konto oder App-Passwort nur für den Versand verwenden.
- Den freigegebenen Ordner für Sicherungen nicht für alle Benutzer freigeben – die Sicherungen enthalten
  die gespeicherten ntfy-Nachrichten, Issue-Titel und -Texte (auch aus privaten Repos) und die Passwort-Hashes.

# Security (English)

Please report vulnerabilities privately via GitHub's *Report a vulnerability* button, not as a public issue.
Every topic, message, token and repo selection belongs to one user and is checked on every endpoint (admins included).
GitHub tokens and ntfy topic names/credentials are treated like passwords: stored in a separate table that is wiped
from every backup, never returned to the UI (masked preview only) and never written to the audit log. GitHub is only
called at `https://api.github.com` (REST). ntfy servers must be http(s), without credentials in the URL, not on the NAS
itself, and redirects are not followed. Content from ntfy and GitHub is always rendered as plain text; only http(s)
links are kept.
