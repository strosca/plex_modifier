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
- **Duplikate**: gleicher TMDB-Treffer bzw. gleicher Titel, gleiches Jahr und gleiche Edition, oder identische Dateigröße. Die vermutlich beste Version wird markiert.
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

Platzhalter: `{titel}` `{original}` `{jahr}` `{edition}` `{id}` `{aufloesung}` `{buchstabe}` `{jahrzehnt}`. `/` trennt Ordner, das letzte Stück ist der Dateiname ohne Endung. Was in `< >` steht, fällt weg, wenn der Film die Angabe nicht hat. `{edition}`, `{id}` und `{aufloesung}` müssen deshalb darin stehen.

In Kodi gehört zur Filmquelle die Option „Movies are in separate folders that match the movie title“: an, wenn jeder Film einen eigenen Ordner hat, sonst aus.

## Installation (Debian/Ubuntu)

```bash
git clone -b kodi https://github.com/strosca/plex_modifier kodi-modifier && cd kodi-modifier
sudo bash install.sh                 # fragt nach dem Filmordner, Port 8788
# oder z.B.:
sudo bash install.sh --root /srv/Medien --port 9000 --user kodi
```

Der Installer macht Folgendes:
- Er kopiert das Programm nach `/opt/kodi-modifier` und legt die Daten in `/var/lib/kodi-modifier` ab.
- Er richtet den systemd-Dienst `kodi-modifier` ein. Der Dienst läuft standardmäßig als **Besitzer des Filmordners**, damit er umbenennen darf.
- Er fragt, ob `ffmpeg` installiert werden soll.
- Am Ende zeigt er die Adresse an, z.B. `http://192.168.1.10:8788/`. Ist der Port belegt, nimmt der Dienst automatisch den nächsten freien.

Für ein Update: `git pull`, dann `sudo bash install.sh` erneut aufrufen. Die Konfiguration bleibt erhalten.
Zum Entfernen: `sudo bash uninstall.sh` (mit `--purge` werden auch Konfiguration und Verlauf gelöscht).

```bash
journalctl -u kodi-modifier -f          # Logs
sudo systemctl restart kodi-modifier    # Neustart
```

Das Tool braucht nur **Python 3.9+** aus der Standardbibliothek. `ffmpeg` ist optional und liefert Auflösung, Laufzeit, eingebettete Titel und Standbilder.

### Ohne Installation testen

```bash
KODIMOD_ROOT=/Medien KODIMOD_DATA=./data python3 -m kodimod
```

## Verbindung zu Kodi (optional)

In Kodi unter *Einstellungen → Dienste → Steuerung* die Steuerung über HTTP erlauben, Benutzer und Passwort setzen, dann Adresse und Zugang hier unter ⚙ eintragen und auf *Testen* tippen. Nach Umbenennungen liest Kodi die Bibliothek dann von selbst neu ein, gesammelt etwa 20 Sekunden nach der letzten Änderung.

**Wichtig:** Für Kodi ist ein umbenannter Film ein neuer Film. „Gesehen“-Status und Fortsetzungspunkt gehen verloren. Am besten räumst du also auf, *bevor* du die Filme zum ersten Mal in Kodi einliest.

## Konfiguration

Fast alles lässt sich in der Weboberfläche unter ⚙ einstellen. Gespeichert wird in `/var/lib/kodi-modifier/config.json`.

| Einstellung | Bedeutung |
|---|---|
| `media_root` | Hauptordner. Unterordner mit „Film“, „Movie“ oder „Kino“ im Namen werden als Filmbibliothek erkannt, Serien- und Musikordner übersprungen. Ohne solche Unterordner gilt `media_root` selbst als Filmbibliothek. |
| `libraries` | Optional: Filmbibliotheken explizit angeben. |
| `layout`, `layout_custom` | Ablageformat: `standard`, `letter`, `decade`, `flat` oder `custom` mit eigener Vorlage. |
| `tmdb_api_key` | Kostenloser [TMDB-Key](https://www.themoviedb.org/settings/api), als v3-Key oder v4-Token. Ohne Key funktioniert alles außer der Online-Suche und den Postern. |
| `tmdb_language` / `title_language` | Bestimmt, welcher Titel in den Namen kommt: der deutsche TMDB-Titel, der Originaltitel oder der Titel aus dem Dateinamen. |
| `folder_id_tag` | Setzt `{tmdb=603}` bzw. `{imdb=tt…}` an die Stelle von `{id}`. Kodi wertet das ab Version 21 aus. |
| `kodi_url`, `kodi_user`, `kodi_password` | Zugang zu Kodi für das automatische Einlesen. |
| `kodi_clean` | Vor dem Einlesen die Kodi-Bibliothek bereinigen. |
| `auth_user`, `auth_password` | Basic-Auth für die Weboberfläche. |
| `port`, `bind` | Netzwerk. Wird erst nach einem Neustart wirksam. |

Umgebungsvariablen haben Vorrang: `KODIMOD_ROOT`, `KODIMOD_PORT`, `KODIMOD_BIND`, `KODIMOD_DATA`, `TMDB_API_KEY`, `KODI_URL`, `KODI_USER`, `KODI_PASSWORD`.

> Die Oberfläche hat ohne gesetzten Login **keinen Zugriffsschutz**. Im Heimnetz ist das okay. Ist der Server von außen erreichbar, unbedingt Benutzer und Passwort setzen oder einen Reverse-Proxy davorschalten.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

## Aufbau

```
kodimod/naming.py     Namen parsen (Titel/Jahr/Edition/Teile)
kodimod/layout.py     Ablageformat: Pfade bauen, prüfen, wiedererkennen
kodimod/scanner.py    Bibliothek durchsuchen, Probleme und Duplikate erkennen, Vorschläge
kodimod/fixer.py      Umbenennungsplan, sichere Ausführung, Journal/Undo, Papierkorb
kodimod/kodi.py       Kodi über JSON-RPC neu einlesen lassen
kodimod/tmdb.py       TMDB-Client mit Cache
kodimod/mediainfo.py  ffprobe/ffmpeg (Mediainfos, Standbilder) mit Cache
kodimod/server.py     HTTP-Server + JSON-API
kodimod/renames.py    rename.json exportieren, importieren, alte Namen erkennen
static/               Weboberfläche (HTML/CSS/JS ohne Build-Schritt)
```
