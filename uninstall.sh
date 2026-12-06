#!/usr/bin/env bash
# Plex Modifier entfernen. Die Filmbibliothek wird NICHT angetastet.
#   sudo ./uninstall.sh            # Programm + Dienst entfernen, Daten behalten
#   sudo ./uninstall.sh --purge    # zusätzlich Konfiguration/Cache/Verlauf löschen
set -euo pipefail
[[ $(id -u) -eq 0 ]] || { echo "Bitte mit sudo ausführen." >&2; exit 1; }

systemctl disable --now plex-modifier 2>/dev/null || true
rm -f /etc/systemd/system/plex-modifier.service
systemctl daemon-reload
rm -rf /opt/plex-modifier
if [[ "${1:-}" == "--purge" ]]; then
  rm -rf /var/lib/plex-modifier
  echo "Programm und Daten entfernt."
else
  echo "Programm entfernt. Daten liegen weiter in /var/lib/plex-modifier (--purge löscht sie)."
fi
echo "Hinweis: Ein evtl. Papierkorb-Ordner .plexmod-trash in der Bibliothek bleibt bestehen."
