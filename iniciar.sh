#!/bin/sh
# Instala lo necesario la primera vez y abre VisorCam (Linux y macOS).
set -e
cd "$(dirname "$0")"
if [ ! -f .venv/listo ]; then
    echo "Preparando VisorCam por primera vez..."
    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    touch .venv/listo
fi
exec .venv/bin/python -m visorcam
