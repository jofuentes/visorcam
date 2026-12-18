# VisorCam

Visor de cámaras Hikvision y Dahua por RTSP para Windows, Linux y macOS.
Hecho con Python, Qt (PySide6) y FFmpeg (PyAV). No necesita VLC ni los SDK de los fabricantes.

## Instalar y abrir

- **Windows:** descarga `VisorCam.exe` desde
  [Releases](https://github.com/jofuentes/visorcam/releases) y ábrelo. No necesita Python.
- **Linux:** con Python 3.12 o superior, `sh instalar-menu.sh` lo prepara y lo añade al menú.
- **macOS:** con Python 3.12 o superior, ejecuta `sh iniciar.sh`.

Pasos completos para Windows, Debian/Ubuntu, Fedora, Arch y macOS, y solución de problemas:
**[MANUAL.md](MANUAL.md)**. Para aprender a usarlo, con imágenes: **[GUIA.md](GUIA.md)**.

## Uso

| Para | Haz esto |
|---|---|
| Añadir una cámara o NVR | **Añadir**; en un NVR/DVR indica su número de canales |
| Ver una cámara | Doble clic en la lista, o arrástrala a una celda |
| Ver todo un NVR | Doble clic en el NVR |
| Cambiar el mosaico | Iconos de la barra, o **Personalizar** (hasta 8×8) |
| Reordenar | Arrastra una celda sobre otra |
| Ampliar una cámara | Doble clic en ella; otro doble clic o Esc para volver |
| Guardar un mosaico | **Vistas › Guardar mosaico actual** |
| Segundo monitor | **Nueva ventana** (estas ventanas no se reabren al iniciar) |
| Pantalla completa | F11 |
| Capturar / grabar | Ctrl+P / Ctrl+R sobre la celda seleccionada |
| Ver lo grabado en el NVR | Selecciona la cámara y pulsa **Grabaciones**; con **Añadir cámara**, hasta 4 a la misma hora, de ×1 a ×8 y **Solo movimiento** |
| Guardar un fragmento de lo grabado | En **Grabaciones**: **Marcar inicio**, **Marcar fin** y **Exportar** |
| Quitar una cámara | Supr |

En el mosaico se usa el substream, que consume poco, y al ampliar se pasa al stream
principal. Se puede fijar otra calidad con clic derecho.

Las grabaciones se guardan en MKV con la calidad original y usan una conexión
adicional al dispositivo. Siguen aunque cambies de mosaico, y se detienen al cerrar.

## En las cámaras

- RTSP activo (puerto 554) y un usuario con permiso de vista en vivo. Es mejor crear uno
  solo para ver que usar `admin`.
- Substream activado. Si no lo está, se usa el principal.

| Marca | Principal | Substream |
|---|---|---|
| Hikvision | `/Streaming/Channels/101` | `/Streaming/Channels/102` |
| Dahua | `/cam/realmonitor?channel=1&subtype=0` | `…&subtype=1` |

Para otras marcas, o modelos con otra ruta, elige **Otra (URL RTSP)**.

Si la contraseña es incorrecta, VisorCam hace un solo intento y se detiene, para que el
equipo no bloquee tu IP. Corrígela en **Editar**.

## Datos guardados

La configuración está en `%APPDATA%\VisorCam`, `~/.config/VisorCam` o
`~/Library/Application Support/VisorCam`. Las contraseñas van al almacén del sistema
(Administrador de credenciales, Llavero o Secret Service). Si en Linux no hay ninguno,
quedan sin cifrar en `config.json`, legible solo por tu usuario, y el programa lo avisa.

RTSP no cifra el vídeo: para ver cámaras desde fuera de la red usa una VPN, no abras el
puerto 554 en el router.

## Desarrollo

    pip install pytest
    python -m pytest
    python tests/servidor_rtsp.py      # NVR simulado de 16 canales en el puerto 8554

Para generar `dist/VisorCam.exe` (en Windows):

    pip install -r requirements.txt pyinstaller
    pyinstaller empaquetado/VisorCam.spec

`VisorCam.exe --diagnostico informe.txt` comprueba el almacén de contraseñas y los códecs.

| Archivo | Contenido |
|---|---|
| `visorcam/motor.py` | Conexión, decodificación, reintentos y grabación (sin Qt) |
| `visorcam/grabaciones.py` | Búsqueda, reproducción y exportación de lo grabado en el NVR (sin Qt) |
| `visorcam/reproduccion.py` | Ventana de grabaciones y línea de tiempo |
| `visorcam/modelo.py` | Dispositivos, URL por marca, mosaicos, configuración |
| `visorcam/nucleo.py` | Estado compartido entre ventanas |
| `visorcam/mosaico.py` | Celdas de vídeo |
| `visorcam/ventana.py`, `dialogos.py` | Ventanas |

## Licencia

VisorCam es software libre bajo la [GNU GPL v3 o posterior](LICENSE). Usa Qt for Python y FFmpeg
(LGPLv3), x264 y x265 (GPLv2+), NumPy (BSD) y keyring (MIT): detalles y obligaciones al
redistribuir el ejecutable en [AVISOS-TERCEROS.md](AVISOS-TERCEROS.md).

Hikvision y Dahua son marcas de sus respectivos dueños. VisorCam es un proyecto independiente, sin
relación con esos fabricantes.
