#!/bin/sh
# Prepara VisorCam y lo añade al menú de aplicaciones (Linux).
#   sh instalar-menu.sh           instalar
#   sh instalar-menu.sh --quitar  quitar del menú
set -e
cd "$(dirname "$0")"
CARPETA=$(pwd)
DESTINO="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ENTRADA="$DESTINO/visorcam.desktop"

if [ "$1" = "--quitar" ]; then
    rm -f "$ENTRADA"
    echo "VisorCam ya no está en el menú. La carpeta $CARPETA sigue intacta."
    exit 0
fi

# Instala las dependencias aquí, donde se ven el progreso y los errores.
sh ./iniciar.sh --preparar

mkdir -p "$DESTINO"
cat > "$ENTRADA" <<FIN
[Desktop Entry]
Type=Application
Name=VisorCam
GenericName=Visor de cámaras
Comment=Ver cámaras Hikvision y Dahua y sus grabaciones
Exec=sh "$CARPETA/iniciar.sh"
Path=$CARPETA
Icon=$CARPETA/empaquetado/visorcam.png
Terminal=false
Categories=AudioVideo;Video;Player;
Keywords=cámaras;CCTV;NVR;RTSP;Hikvision;Dahua;
StartupWMClass=visorcam
FIN
chmod 644 "$ENTRADA"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DESTINO" >/dev/null 2>&1 || true
echo "Listo: VisorCam ya está en el menú de aplicaciones."
echo "Si mueves la carpeta $CARPETA, vuelve a ejecutar este script."
