# Kodi Modifier

Ein Web-Tool für den eigenen Server. Es durchsucht deine Filmsammlung, findet Filme und Ordner, die Kodi nicht sauber zuordnen kann, erkennt Duplikate und benennt alles per Klick um. Grundlage ist die [Kodi-Konvention](https://kodi.wiki/view/Naming_video_files/Movies):

```
/Medien/Filme/The Matrix (1999)/The Matrix (1999).mkv
/Medien/Filme/The Matrix (1999)/The Matrix (1999).de.srt
/Medien/Filme/Kill Bill - Volume 1 (2003)/Kill Bill - Volume 1 (2003) - pt1.avi
```

Das ist die Kodi-Ausgabe des Plex Modifiers. Beide können nebeneinander laufen: eigener Dienst, eigener Port, eigene Daten.

## Funktionen

- **Filmliste** als Poster-Raster oder Tabelle, mit Suche, Filtern und Sortierung. Poster kommen von TMDB oder aus einer `poster.jpg` im Filmordner.
- **Ablageformat nach Wunsch**, mit Vorschau (siehe unten)
- **Prüfungen**:
  - Datei, Ordner oder Ort passt nicht zum gewählten Format, mehrere Filme teilen sich einen Ordner
  - Release-Tags im Namen (`1080p.x264-GROUP`), Jahr fehlt, Titel unklar (`VTS_01_1`, Hash-Namen)
  - Untertitel falsch benannt oder in einem `Subs/`-Ordner
  - Junk-Dateien (Samples, `.txt`, `.url`), leere Ordner, Bonusmaterial außerhalb von `Extras`
- **Duplikate**: gleicher TMDB-Treffer bzw. gleicher Titel, gleiches Jahr und gleiche Edition, oder identische Dateigröße. Die vermutlich beste Version wird markiert und begründet:
  - Gewertet werden Auflösung, Videobitrate (ohne geschätzten Ton) und Codec; bei fast gleicher Wertung entscheiden HDR, Tonkanäle und Bitrate. 720p mit 10 Mbit/s schlägt so 1080p mit 2,7 Mbit/s.
  - Breitbildfilme ohne schwarze Balken (1920×784) zählen als 1080p.
  - Hinweise bei unbekannter Tonsprache, fehlendem deutschen Ton oder abweichender Laufzeit. Gelöscht wird nichts automatisch.
  - Die Richtwerte stehen oben in `kodimod/quality.py`.
- **Auto-Fix**: Ordner anlegen, Dateien verschieben und umbenennen, mehrteilige Filme als `- pt1`/`- pt2`, Untertitel samt Sprachkürzel mitnehmen, Junk-Dateien optional in den Papierkorb. Vor dem Ausführen siehst du eine Vorschau.
- **Identifizieren bei unklaren Titeln**: TMDB-Suche mit Postern, Vergleich der Laufzeit, Standbilder aus dem Film, eingebettete Titel, manuelle Eingabe mit Live-Vorschau.
- **MediathekView-Downloads** (`Thema-Titel (Zusatz)-09.mp4`): Rubrik, Sender-Zusätze und Nummer werden entfernt, die Infodatei (`.txt`) und Untertitel berücksichtigt. Serienfolgen werden markiert und nicht automatisch umbenannt.
- **Umbenennungsliste (`rename.json`)**: Wer dieselben Filme noch unter den alten Namen hat, kann die Arbeit eines anderen übernehmen. Listen sind mit dem Plex Modifier austauschbar.
  - *Einstellungen → Umbenennungsliste → Exportieren* schreibt alle Umbenennungen aus dem Verlauf in eine Datei. Pfade stehen nicht drin.
  - *Importieren* benennt nichts um, es entstehen nur Vorschläge mit der Markierung „Aus Liste“. Der neue Name folgt immer dem hier gewählten Format.
  - Erkannt wird am alten Datei- oder Ordnernamen, Endung und Größe sind egal. Allerweltsnamen wie `title_t00` zählen nur, wenn auch die Laufzeit passt.
  - Nennt TMDB einen anderen Film, erscheint eine Warnung mit beiden Möglichkeiten. Der Auto-Fix wählt solche Filme nie von selbst aus.
- **Sicherheit**:
  - Vorhandene Dateien werden nie überschrieben, und es wird nichts außerhalb der Bibliothek angefasst.
  - Jede Aktion landet im Verlauf und lässt sich **rückgängig machen**.
  - „Löschen“ verschiebt nur in den Ordner `.kodimod-trash` in der Bibliothek. Kodi lässt ihn wegen der Datei `.nomedia` aus.

## Ablageformat

Einstellbar unter ⚙ → *Ablageformat*. Die Vorschau zeigt Beispiele, Filme aus deiner Bibliothek und wie viele noch nicht passen. Beim Speichern wird nichts umbenannt: Was nicht passt, erscheint unter „Probleme“ und lässt sich dort prüfen und per Auto-Fix verschieben.

| Format | Ergebnis |
|---|---|
| Ein Ordner pro Film (Standard) | `Matrix (1999)/Matrix (1999).mkv` |
| Nach Anfangsbuchstabe | `M/Matrix (1999)/Matrix (1999).mkv` |
| Nach Jahrzehnt | `1990er/Matrix (1999)/Matrix (1999).mkv` |
| Alle Filme in einem Ordner | `Matrix (1999).mkv` |
| Eigenes Format | frei, z. B. `{jahr}/{titel} ({jahr})/{titel} ({jahr})< [{aufloesung}]>` |

Platzhalter: `{titel}` `{original}` `{jahr}` `{edition}` `{3d}` `{id}` `{aufloesung}` `{buchstabe}` `{jahrzehnt}`. `/` trennt Ordner, das letzte Stück ist der Dateiname ohne Endung. Was in `< >` steht, fällt weg, wenn der Film die Angabe nicht hat. `{edition}`, `{3d}`, `{id}` und `{aufloesung}` müssen deshalb darin stehen.

### 3D-Filme

Kodi erkennt 3D an den Videodaten oder am Dateinamen. Dort müssen `3D` **und** die Anordnung stehen, deshalb heißen 3D-Filme hier z. B. `Avatar (2009) - 3D HSBS.mkv`:

| Angabe | Bedeutung |
|---|---|
| `3D HSBS` / `3D SBS` | nebeneinander, halbe / volle Breite |
| `3D HTAB` / `3D TAB` | übereinander (auch „OU“), halbe / volle Höhe |
| `3D MVC` | Blu-ray 3D. Ob das läuft, hängt vom Abspielgerät ab, der Name ändert daran nichts. |
| `3D` | Anordnung unbekannt, unter „Anpassen“ auswählen |

- Erkannt werden alle üblichen Schreibweisen (`H-SBS`, `Half-OU`, `3DSBS` …), Angaben in den Videodaten und Maße wie 3840×1080.
- Die Angabe geht beim Umbenennen nicht verloren. Fehlt `{3d}` in einem eigenen Format, hängt sie trotzdem am Namen.
- Schreibweisen, die Kodi schon versteht (`Avatar (2009).3D.HSBS.mkv`), gelten als richtig.
- Von Hand Gewähltes hat Vorrang und bleibt auch nach dem Umbenennen gespeichert.
- 2D und 3D desselben Films sind keine Duplikate.

In Kodi gehört zur Filmquelle die Option „Movies are in separate folders that match the movie title“: an, wenn jeder Film einen eigenen Ordner hat, sonst aus.

## Starten

Das Programm erkennt selbst, ob es unter Windows oder Linux läuft, und richtet sich danach. Es läuft am besten auf dem Gerät, an dem die Platten hängen. Kodi darf woanders laufen.

### Windows

1. Oben auf GitHub den Branch `kodi` wählen, *Code → Download ZIP*, und die Datei **entpacken** (oder `git clone -b kodi https://github.com/strosca/plex_modifier kodi-modifier`).
2. **`start.bat`** doppelklicken. Warnt Windows, auf *Weitere Informationen → Trotzdem ausführen*.
3. Fehlen Python oder ffmpeg, bietet das Skript die Installation an. Danach öffnet sich der Browser.

Das schwarze Fenster offen lassen, solange du das Programm benutzt. Es ist nur vom Laptop selbst aus erreichbar. Einstellungen und Verlauf liegen in `%LOCALAPPDATA%\Kodi Modifier`.

### Linux und Raspberry Pi OS

Zum Ausprobieren oder für gelegentliche Nutzung:

```bash
git clone -b kodi https://github.com/strosca/plex_modifier kodi-modifier && cd kodi-modifier
python3 start.py
```

Als Dauerdienst, der beim Hochfahren startet und im ganzen Heimnetz erreichbar ist:

```bash
sudo bash install.sh                 # fragt nach dem Filmordner, Port 8788
sudo bash install.sh --root /srv/Medien --port 9000 --user kodi   # oder mit Angaben
```

Der Installer kopiert das Programm nach `/opt/kodi-modifier`, legt die Daten in `/var/lib/kodi-modifier` ab und richtet den systemd-Dienst `kodi-modifier` ein. Der Dienst läuft standardmäßig als **Besitzer des Filmordners**, damit er umbenennen darf. Für ein Update `git pull` und den Installer erneut aufrufen, zum Entfernen `sudo bash uninstall.sh` (`--purge` löscht auch Konfiguration und Verlauf).

```bash
journalctl -u kodi-modifier -f          # Logs
sudo systemctl restart kodi-modifier    # Neustart
```

Auf reinen Kodi-Systemen wie LibreELEC gibt es kein `apt`, dort funktioniert der Installer nicht.

### Umzug auf ein anderes Gerät

Die sauberen Namen stecken in den Dateien. Platten umstecken, Programm dort starten, Filmordner und TMDB-Key neu eintragen. Nur der Verlauf zum Rückgängigmachen zieht nicht mit um.

Neu hier? Das **Fragezeichen oben rechts** erklärt das Konzept in fünf kurzen Karten.

## Filmordner auf mehreren Platten

Unter ⚙ → *Filmordner* beliebig viele Ordner hinzufügen, pro Platte einen. Wählst du ein ganzes Laufwerk und darin liegt ein Ordner wie `Filme`, wird nur dieser genommen.

- Duplikate werden über alle Platten hinweg gefunden, mit Angabe, wo welche Kopie liegt.
- Beim Umbenennen bleibt jeder Film auf seiner Platte, auch der Papierkorb liegt dort.
- Fehlt eine Platte, erscheint eine Warnung. Kodis Bibliothek wird dann nicht bereinigt, sonst würde Kodi die Filme darauf vergessen.

## Selbst erweitern

Das Programm braucht nur **Python 3.9+**, keine Pakete, keinen Build-Schritt. Code ändern, Fenster schließen, neu starten. Alles, was sich zwischen Windows und Linux unterscheidet, steht in `kodimod/system.py`. GitHub führt die Tests bei jedem Push auf beiden Systemen aus. `ffmpeg` ist optional und liefert Auflösung, Laufzeit, eingebettete Titel und Standbilder.

## Verbindung zu Kodi (optional)

In Kodi unter *Einstellungen → Dienste → Steuerung* die Steuerung über HTTP erlauben, Benutzer und Passwort setzen, dann Adresse und Zugang hier unter ⚙ eintragen und auf *Testen* tippen. Nach Umbenennungen liest Kodi die Bibliothek dann von selbst neu ein, gesammelt etwa 20 Sekunden nach der letzten Änderung.

**Wichtig:** Für Kodi ist ein umbenannter Film ein neuer Film. „Gesehen“-Status und Fortsetzungspunkt gehen verloren. Am besten räumst du also auf, *bevor* du die Filme zum ersten Mal in Kodi einliest.

## Konfiguration

Fast alles lässt sich in der Weboberfläche unter ⚙ einstellen. Gespeichert wird in `config.json` im Datenordner (Linux-Dienst: `/var/lib/kodi-modifier`, Windows: `%LOCALAPPDATA%\Kodi Modifier`).

| Einstellung | Bedeutung |
|---|---|
| `libraries` | Die Filmordner aus den Einstellungen. |
| `media_root` | Vom Linux-Installer gesetzter Hauptordner, gilt nur ohne eigene Filmordner. Unterordner mit „Film“, „Movie“ oder „Kino“ im Namen werden als Filmbibliothek erkannt, Serien- und Musikordner übersprungen. Ohne solche Unterordner gilt `media_root` selbst als Filmbibliothek. |
| `layout`, `layout_custom` | Ablageformat: `standard`, `letter`, `decade`, `flat` oder `custom` mit eigener Vorlage. |
| `tmdb_api_key` | Kostenloser [TMDB-Key](https://www.themoviedb.org/settings/api), als v3-Key oder v4-Token. Ohne Key funktioniert alles außer der Online-Suche und den Postern. |
| `tmdb_language` / `title_language` | Bestimmt, welcher Titel in den Namen kommt: der deutsche TMDB-Titel, der Originaltitel oder der Titel aus dem Dateinamen. |
| `folder_id_tag` | Setzt `{tmdb=603}` bzw. `{imdb=tt…}` an die Stelle von `{id}`. Kodi wertet das ab Version 21 aus. |
| `kodi_url`, `kodi_user`, `kodi_password` | Zugang zu Kodi für das automatische Einlesen. |
| `kodi_clean` | Vor dem Einlesen die Kodi-Bibliothek bereinigen. |
| `auth_user`, `auth_password` | Basic-Auth für die Weboberfläche. |
| `port`, `bind` | Netzwerk, wirkt nach einem Neustart. `bind` ist unter Windows `127.0.0.1` (nur dieser Rechner), mit `0.0.0.0` im ganzen Netz erreichbar. |

Umgebungsvariablen haben Vorrang: `KODIMOD_ROOT`, `KODIMOD_PORT`, `KODIMOD_BIND`, `KODIMOD_DATA`, `TMDB_API_KEY`, `KODI_URL`, `KODI_USER`, `KODI_PASSWORD`.

> Die Oberfläche hat ohne gesetzten Login **keinen Zugriffsschutz**. Im Heimnetz ist das okay. Ist der Server von außen erreichbar, unbedingt Benutzer und Passwort setzen oder einen Reverse-Proxy davorschalten.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

## Aufbau

```
start.py, start.bat   Start unter Windows und Linux
kodimod/system.py     Unterschiede zwischen Windows und Linux
kodimod/folders.py    Filmordner auf mehreren Platten
kodimod/naming.py     Namen parsen (Titel/Jahr/Edition/Teile)
kodimod/layout.py     Ablageformat: Pfade bauen, prüfen, wiedererkennen
kodimod/stereo.py     3D-Angaben erkennen und für Kodi schreiben
kodimod/scanner.py    Bibliothek durchsuchen, Probleme und Duplikate erkennen, Vorschläge
kodimod/quality.py    Auflösung einstufen, Kopien nach Bildqualität vergleichen
kodimod/fixer.py      Umbenennungsplan, sichere Ausführung, Journal/Undo, Papierkorb
kodimod/kodi.py       Kodi über JSON-RPC neu einlesen lassen
kodimod/tmdb.py       TMDB-Client mit Cache
kodimod/mediainfo.py  ffprobe/ffmpeg (Mediainfos, Standbilder) mit Cache
kodimod/server.py     HTTP-Server + JSON-API
kodimod/renames.py    rename.json exportieren, importieren, alte Namen erkennen
static/               Weboberfläche (HTML/CSS/JS ohne Build-Schritt)
```
