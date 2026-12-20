#!/usr/bin/env python3
"""Kodi Modifier starten – unter Windows und Linux gleich.

    Windows:  Doppelklick auf start.bat
    Linux:    python3 start.py          (als Dauerdienst: sudo bash install.sh)

Öffnet die Oberfläche im Browser. Beenden: Fenster schließen oder Strg+C.
"""
import os
import sys

if sys.version_info < (3, 9):
    sys.exit("Python 3.9 oder neuer wird benötigt, gefunden: " + sys.version.split()[0])

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(errors="replace")  # alte Windows-Konsolen kennen nicht jedes Zeichen

from kodimod.server import main  # noqa: E402

if __name__ == "__main__":
    main(desktop=True)
