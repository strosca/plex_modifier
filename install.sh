#!/usr/bin/env bash
# Kodi Modifier – Installation als systemd-Dienst (Debian/Ubuntu)
#
#   sudo ./install.sh                      # Standard: /Medien, Port 8788 (oder nächster freier)
#   sudo ./install.sh --root /srv/Medien --port 9000 --user kodi
#   sudo ./install.sh --no-ffmpeg          # ohne ffmpeg (keine Mediainfos/Standbilder)
#
# Erneut ausführen = Update (Konfiguration bleibt erhalten).
set -euo pipefail

INSTALL_DIR=/opt/kodi-modifier
DATA_DIR=/var/lib/kodi-modifier
SERVICE=kodi-modifier
MEDIA_ROOT=/Medien
PORT=8788
RUN_USER=""
ROOT_GIVEN=no
WITH_FFMPEG=auto

while [[ $# -gt 0 ]]; do
  case "$1" in
    --root) MEDIA_ROOT="$2"; ROOT_GIVEN=yes; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --user) RUN_USER="$2"; shift 2 ;;
    --no-ffmpeg) WITH_FFMPEG=no; shift ;;
    --with-ffmpeg) WITH_FFMPEG=yes; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "Unbekannte Option: $1" >&2; exit 1 ;;
  esac
done

c_ok()   { printf '\033[32m✓\033[0m %s\n' "$*"; }
c_info() { printf '\033[36m→\033[0m %s\n' "$*"; }
c_warn() { printf '\033[33m!\033[0m %s\n' "$*"; }

if [[ $(id -u) -ne 0 ]]; then
  echo "Bitte mit sudo ausführen: sudo $0 $*" >&2
  exit 1
fi

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ -d "$SRC_DIR/kodimod" && -d "$SRC_DIR/static" ]] || { echo "kodimod/ bzw. static/ nicht gefunden – im Projektordner ausführen." >&2; exit 1; }

# --- Python -------------------------------------------------------------------
if ! command -v python3 >/dev/null 2>&1; then
  c_info "Installiere python3 …"
  apt-get update -qq && apt-get install -y -qq python3
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "Python >= 3.9 wird benötigt (gefunden: $(python3 --version 2>&1))." >&2
  exit 1
fi
c_ok "$(python3 --version)"

# --- ffmpeg (optional) --------------------------------------------------------
if command -v ffprobe >/dev/null 2>&1; then
  c_ok "ffmpeg vorhanden"
elif [[ "$WITH_FFMPEG" == "yes" ]]; then
  c_info "Installiere ffmpeg …"; apt-get update -qq && apt-get install -y -qq ffmpeg
elif [[ "$WITH_FFMPEG" == "auto" && -t 0 ]]; then
  read -r -p "ffmpeg installieren (Auflösung/Laufzeit erkennen, Standbilder zur Identifikation)? [J/n] " ans
  if [[ ! "$ans" =~ ^[nN] ]]; then apt-get update -qq && apt-get install -y -qq ffmpeg; fi
else
  c_warn "ffmpeg nicht installiert – optional: sudo apt install ffmpeg"
fi

# --- Filmordner ---------------------------------------------------------------
if [[ "$ROOT_GIVEN" == no && ! -f "$DATA_DIR/config.json" && -t 0 ]]; then
  read -r -p "In welchem Ordner liegen deine Filme? [$MEDIA_ROOT] " ans
  MEDIA_ROOT="${ans:-$MEDIA_ROOT}"
fi

# --- Benutzer -----------------------------------------------------------------
if [[ ! -d "$MEDIA_ROOT" ]]; then
  c_warn "$MEDIA_ROOT existiert (noch) nicht – Pfad später in den Einstellungen anpassen."
fi
if [[ -z "$RUN_USER" ]]; then
  if [[ -d "$MEDIA_ROOT" ]]; then RUN_USER="$(stat -c %U "$MEDIA_ROOT")"; else RUN_USER=root; fi
fi
id "$RUN_USER" >/dev/null 2>&1 || { echo "Benutzer $RUN_USER existiert nicht." >&2; exit 1; }
RUN_GROUP="$(id -gn "$RUN_USER")"
if [[ "$RUN_USER" == "root" ]]; then
  c_warn "Dienst läuft als root (Besitzer von $MEDIA_ROOT). Alternativ: --user <name>"
fi
c_ok "Dienst-Benutzer: $RUN_USER:$RUN_GROUP"

# --- Dateien ------------------------------------------------------------------
systemctl stop "$SERVICE" 2>/dev/null || true
mkdir -p "$INSTALL_DIR" "$DATA_DIR"
rm -rf "$INSTALL_DIR/kodimod" "$INSTALL_DIR/static"
cp -r "$SRC_DIR/kodimod" "$SRC_DIR/static" "$INSTALL_DIR/"
find "$INSTALL_DIR" -name '__pycache__' -type d -prune -exec rm -rf {} +
chown -R root:root "$INSTALL_DIR"
chmod -R a+rX "$INSTALL_DIR"
chown -R "$RUN_USER:$RUN_GROUP" "$DATA_DIR"
chmod 750 "$DATA_DIR"
c_ok "Programm nach $INSTALL_DIR kopiert"

if [[ ! -f "$DATA_DIR/config.json" ]]; then
  python3 - "$DATA_DIR/config.json" "$MEDIA_ROOT" "$PORT" <<'PY'
import json, sys
path, root, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
with open(path, "w", encoding="utf-8") as f:
    json.dump({"media_root": root, "port": port}, f, indent=2)
PY
  chown "$RUN_USER:$RUN_GROUP" "$DATA_DIR/config.json"
  chmod 600 "$DATA_DIR/config.json"
  c_ok "Konfiguration angelegt: $DATA_DIR/config.json"
else
  c_ok "Bestehende Konfiguration bleibt erhalten"
fi

# --- systemd ------------------------------------------------------------------
cat > "/etc/systemd/system/$SERVICE.service" <<UNIT
[Unit]
Description=Kodi Modifier – Filmbibliothek für Kodi prüfen und umbenennen
After=network-online.target remote-fs.target
Wants=network-online.target

[Service]
Type=simple
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=$INSTALL_DIR
Environment=KODIMOD_DATA=$DATA_DIR
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONIOENCODING=utf-8
ExecStart=$(command -v python3) -m kodimod
Restart=on-failure
RestartSec=5
UMask=0002
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=full

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl stop "$SERVICE" 2>/dev/null || true
# Alte, von Hand gestartete Instanzen beenden – sonst blockieren sie den Port
# und der Dienst müsste auf einen anderen ausweichen.
STALE="$(pgrep -f -- '-m kodimod' | grep -vx "$$" || true)"
if [[ -n "$STALE" ]]; then
  c_warn "Beende alte Kodi-Modifier-Instanz(en): $(echo $STALE | tr '
' ' ')"
  kill $STALE 2>/dev/null || true
  for _ in $(seq 1 10); do
    pgrep -f -- '-m kodimod' | grep -vx "$$" >/dev/null || break
    sleep 0.5
  done
  kill -9 $(pgrep -f -- '-m kodimod' | grep -vx "$$") 2>/dev/null || true
fi
rm -f "$DATA_DIR/port"
systemctl enable "$SERVICE" >/dev/null 2>&1
systemctl start "$SERVICE"
c_ok "Dienst $SERVICE gestartet"

# Port abwarten (der Dienst wartet bis zu 20 s auf den eingestellten Port)
for _ in $(seq 1 60); do
  [[ -s "$DATA_DIR/port" ]] && break
  sleep 0.5
done
REAL_PORT="$(cat "$DATA_DIR/port" 2>/dev/null || echo "$PORT")"
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$INSTALL_DIR/kodimod/__init__.py")"
PORT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("port", 8788))' "$DATA_DIR/config.json" 2>/dev/null || echo "$PORT")"
c_ok "Installierte Version: $VERSION"

# Läuft noch eine von Hand gestartete (alte) Instanz? Die würde den Port blockieren.
MAINPID="$(systemctl show -p MainPID --value "$SERVICE" 2>/dev/null || echo 0)"
OTHERS="$(pgrep -f -- '-m kodimod' | grep -vx "$MAINPID" | grep -vx "$$" || true)"
if [[ -n "$OTHERS" ]]; then
  echo
  c_warn "Es läuft noch eine andere Kodi-Modifier-Instanz (PID: $(echo $OTHERS | tr '\n' ' '))."
  c_warn "Die ist vermutlich alt und belegt Port $PORT. Beenden mit:  sudo kill $(echo $OTHERS | tr '\n' ' ')"
  c_warn "danach:  sudo systemctl restart $SERVICE"
fi
if [[ "$REAL_PORT" != "$PORT" ]]; then
  c_warn "Port $PORT war belegt – der Dienst läuft auf $REAL_PORT."
fi
echo
c_ok "Fertig!  Web-Oberfläche:  http://${IP:-localhost}:${REAL_PORT}/"
echo "   Logs:      journalctl -u $SERVICE -f"
echo "   Neustart:  sudo systemctl restart $SERVICE"
echo "   Tipp:      In den Einstellungen einen kostenlosen TMDB-API-Key hinterlegen."
