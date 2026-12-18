#!/bin/sh
# Instala lo necesario la primera vez y abre VisorCam (Linux y macOS).
# Con --preparar solo instala, sin abrirlo.
set -e
cd "$(dirname "$0")"

if [ ! -f .venv/listo ]; then
    # En macOS 13 la última versión de Qt instalable no admite Python 3.15.
    TOPE=99
    RANGO="3.12 o superior"
    if [ "$(uname -s)" = Darwin ] && [ "$(sw_vers -productVersion | cut -d. -f1)" -lt 14 ]; then
        if [ "$(uname -m)" = arm64 ]; then
            echo "En un Mac con Apple Silicon hace falta macOS 14 o superior. Consulta MANUAL.md." >&2
            exit 1
        fi
        TOPE=15
        RANGO="3.12, 3.13 o 3.14"
    fi
    # El python3 de macOS suele ser 3.9: se busca uno que sirva.
    PY=""
    for p in python3 python3.14 python3.13 python3.12; do
        if "$p" -c "import sys; sys.exit(not (3, 12) <= sys.version_info[:2] < (3, $TOPE))" >/dev/null 2>&1; then
            PY=$p
            break
        fi
    done
    if [ -z "$PY" ]; then
        echo "Falta Python $RANGO. Consulta MANUAL.md." >&2
        exit 1
    fi
    echo "Preparando VisorCam por primera vez..."
    "$PY" -m venv --clear .venv
    .venv/bin/python -m pip install -r requirements.txt
    touch .venv/listo
fi
if [ "$1" = "--preparar" ]; then
    echo "Dependencias listas."
    exit 0
fi
exec .venv/bin/python -m visorcam
