#!/bin/sh
# Instala lo necesario la primera vez y abre VisorCam (Linux y macOS).
set -e
cd "$(dirname "$0")"

if [ ! -f .venv/listo ]; then
    # El python3 de macOS suele ser 3.9: se busca uno que sirva.
    PY=""
    for p in python3 python3.14 python3.13 python3.12; do
        if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 12))' >/dev/null 2>&1; then
            PY=$p
            break
        fi
    done
    if [ -z "$PY" ]; then
        echo "Falta Python 3.12 o superior. Consulta MANUAL.md." >&2
        exit 1
    fi
    echo "Preparando VisorCam por primera vez..."
    "$PY" -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    touch .venv/listo
fi
exec .venv/bin/python -m visorcam
