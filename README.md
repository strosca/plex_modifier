# Plex Modifier

Ein Web-Tool für den eigenen Server. Es durchsucht deine Plex-Filmbibliothek (Standard: `/Plex`), findet Filme und Ordner, die nicht nach der [Plex-Konvention](https://support.plex.tv/articles/naming-and-organizing-your-movie-media-files/) benannt sind, erkennt Duplikate und benennt alles per Klick sauber um.

```
/Plex/Filme/The Matrix (1999)/The Matrix (1999).mkv
/Plex/Filme/The Matrix (1999)/The Matrix (1999).de.srt
/Plex/Filme/Kill Bill - Volume 1 (2003)/Kill Bill - Volume 1 (2003) - pt1.avi
```

## Funktionen

- **Filmliste** als Poster-Raster oder Tabelle, mit Suche, Filtern und Sortierung. Poster kommen von TMDB oder aus einer `poster.jpg` im Filmordner.
- **Prüfungen**:
  - Datei liegt lose im Bibliotheksordner, oder mehrere Filme teilen sich einen Ordner
  - Ordnername nicht im Format `Titel (Jahr)`, Release-Tags im Namen (`1080p.x264-GROUP`), Jahr fehlt, Titel unklar (`VTS_01_1`, Hash-Namen)
  - Dateiname passt nicht zum Ordner, Untertitel falsch benannt oder in einem `Subs/`-Ordner
  - Junk-Dateien (Samples, `.txt`, `.url`), leere Ordner, verschachtelte Ordner
- **Duplikate**: gleicher TMDB-Treffer bzw. gleicher Titel, gleiches Jahr und gleiche Edition, oder identische Dateigröße. Die vermutlich beste Version wird markiert und begründet:
  - Gewertet werden Auflösung, Videobitrate (ohne geschätzten Ton) und Codec; bei fast gleicher Wertung entscheiden HDR, Tonkanäle und Bitrate. 720p mit 10 Mbit/s schlägt so 1080p mit 2,7 Mbit/s.
  - Breitbildfilme ohne schwarze Balken (1920×784) zählen als 1080p.
  - Hinweise bei unbekannter Tonsprache, fehlendem deutschen Ton oder abweichender Laufzeit. Gelöscht wird nichts automatisch.
  - Die Richtwerte stehen oben in `plexmod/quality.py`.
- **Auto-Fix**: Ordner anlegen, Dateien verschieben und umbenennen, mehrteilige Filme als `- pt1`/`- pt2`, Untertitel samt Sprachkürzel mitnehmen, Junk-Dateien optional in den Papierkorb. Vor dem Ausführen siehst du eine Vorschau.
- **Identifizieren bei unklaren Titeln**:
  - TMDB-Suche mit Postern, Inhaltsangabe, deutschem Titel und Originaltitel
  - Vergleich der Laufzeit mit der Datei („Laufzeit passt“)
  - Standbilder aus dem Film und eingebettete Titel aus den Container-Metadaten
  - manuelle Eingabe von Titel, Jahr und Edition, mit Live-Vorschau des neuen Namens
- **MediathekView-Downloads** (`Thema-Titel (Zusatz)-09.mp4`):
  - Rubrik/Thema, Sender-Zusätze wie „(Originalversion mit Untertitel)“, „Spielfilm:“ und die Nummer werden entfernt.
  - Liegt die Infodatei (`.txt`) daneben, kommt der vollständige Titel von dort.
  - Abgeschnittene Titel findet die TMDB-Suche über Präfix-Treffer und den Laufzeitvergleich mit der Datei.
  - Untertitel (`.srt/.ass/.vtt/.ttml`) wandern mit und bekommen das Kürzel `.de`.
  - Serienfolgen (`Folge 12`, `S01/E02`) werden markiert und nicht automatisch umbenannt.
- **Umbenennungsliste (`rename.json`)**: Wer dieselben Filme noch unter den alten Namen hat, kann deine Arbeit übernehmen.
  - *Einstellungen → Umbenennungsliste → Exportieren* schreibt alle Umbenennungen aus dem Verlauf in eine Datei: alter Name, Titel, Jahr, Edition, dazu TMDB-ID und Laufzeit, soweit bekannt. Pfade stehen nicht drin.
  - *Importieren* an derselben Stelle liest so eine Datei ein. Umbenannt wird dabei nichts, es entstehen nur Vorschläge mit der Markierung „Aus Liste“. Alle anderen Filme laufen wie gewohnt über TMDB und Dateinamen.
  - Erkannt wird am alten Datei- oder Ordnernamen, Endung und Größe sind egal (auch neu kodierte Filme). Allerweltsnamen wie `title_t00` zählen nur, wenn auch die Laufzeit passt.
  - Nennt TMDB einen anderen Film, erscheint eine Warnung mit beiden Möglichkeiten. Der Auto-Fix wählt solche Filme nie von selbst aus.
- **Sicherheit**:
  - Vorhandene Dateien werden nie überschrieben, und es wird nichts außerhalb der Bibliothek angefasst.
  - Jede Aktion landet im Verlauf und lässt sich **rückgängig machen**.
  - „Löschen“ verschiebt nur in den Ordner `.plexmod-trash` in der Bibliothek. Plex ignoriert ihn über `.plexignore`.
- **Optional**: Nach Änderungen stößt das Tool den Plex-Bibliotheksscan an (Plex-URL und Token nötig). Ein Login per Benutzer und Passwort ist ebenfalls möglich.

Das Tool braucht nur **Python 3.9+** aus der Standardbibliothek. Pakete per pip sind nicht nötig. `ffmpeg` ist optional und liefert Auflösung, Laufzeit, eingebettete Titel und Standbilder.

## Installation (Debian/Ubuntu)

```bash
git clone <dieses-repo> plex-modifier && cd plex-modifier
sudo bash install.sh                 # Bibliothek /Plex, Port 8787
# oder z.B.:
sudo bash install.sh --root /srv/Plex --port 9000 --user jakob
```

Der Installer macht Folgendes:
- Er kopiert das Programm nach `/opt/plex-modifier` und legt die Daten in `/var/lib/plex-modifier` ab.
- Er richtet den systemd-Dienst `plex-modifier` ein. Der Dienst läuft standardmäßig als **Besitzer von `/Plex`**, damit er umbenennen darf.
- Er fragt, ob `ffmpeg` installiert werden soll.
- Am Ende zeigt er die Adresse an, z.B. `http://192.168.1.10:8787/`. Ist der Port belegt, nimmt der Dienst automatisch den nächsten freien.

Für ein Update ziehst du die neue Version und rufst `sudo bash install.sh` erneut auf. Die Konfiguration bleibt erhalten.
Zum Entfernen: `sudo bash uninstall.sh` (mit `--purge` werden auch Konfiguration und Verlauf gelöscht).

```bash
journalctl -u plex-modifier -f          # Logs
sudo systemctl restart plex-modifier    # Neustart
```

### Ohne Installation testen

```bash
PLEXMOD_ROOT=/Plex PLEXMOD_DATA=./data python3 -m plexmod
```

## Konfiguration

Fast alles lässt sich in der Weboberfläche unter ⚙ einstellen. Gespeichert wird in `/var/lib/plex-modifier/config.json`.

| Einstellung | Bedeutung |
|---|---|
| `plex_root` | Hauptordner. Unterordner mit „Film“, „Movie“ oder „Kino“ im Namen werden als Filmbibliothek erkannt, Serien- und Musikordner übersprungen. Ohne solche Unterordner gilt `plex_root` selbst als Filmbibliothek. |
| `libraries` | Optional: Filmbibliotheken explizit angeben. |
| `tmdb_api_key` | Kostenloser [TMDB-Key](https://www.themoviedb.org/settings/api), als v3-Key oder v4-Token. Ohne Key funktioniert alles außer der Online-Suche und den Postern. |
| `tmdb_language` / `title_language` | Bestimmt, welcher Titel in den Ordnernamen kommt: der deutsche TMDB-Titel, der Originaltitel oder der Titel aus dem Dateinamen. |
| `folder_id_tag` | Hängt `{tmdb-603}` bzw. `{imdb-tt…}` an den Ordnernamen an. Plex empfiehlt das für eine eindeutige Zuordnung. |
| `plex_url`, `plex_token` | Damit wird Plex nach Änderungen automatisch neu gescannt. |
| `auth_user`, `auth_password` | Basic-Auth für die Weboberfläche. |
| `port`, `bind` | Netzwerk. Wird erst nach einem Neustart wirksam. |

Umgebungsvariablen haben Vorrang: `PLEXMOD_ROOT`, `PLEXMOD_PORT`, `PLEXMOD_BIND`, `PLEXMOD_DATA`, `TMDB_API_KEY`, `PLEX_URL`, `PLEX_TOKEN`.

> Die Oberfläche hat ohne gesetzten Login **keinen Zugriffsschutz**. Im Heimnetz ist das okay. Ist der Server von außen erreichbar, unbedingt Benutzer und Passwort setzen oder einen Reverse-Proxy davorschalten.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

## Aufbau

```
plexmod/naming.py     Namen parsen (Titel/Jahr/Edition/Teile), Plex-Namen bauen und prüfen
plexmod/scanner.py    Bibliothek durchsuchen, Probleme und Duplikate erkennen, Vorschläge
plexmod/quality.py    Auflösung einstufen, Kopien nach Bildqualität vergleichen
plexmod/fixer.py      Umbenennungsplan, sichere Ausführung, Journal/Undo, Papierkorb
plexmod/tmdb.py       TMDB-Client mit Cache
plexmod/mediainfo.py  ffprobe/ffmpeg (Mediainfos, Standbilder) mit Cache
plexmod/server.py     HTTP-Server + JSON-API
plexmod/renames.py    rename.json exportieren, importieren, alte Namen erkennen
static/               Weboberfläche (HTML/CSS/JS ohne Build-Schritt)
```
