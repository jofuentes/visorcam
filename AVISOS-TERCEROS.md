# Licencias de VisorCam y de sus componentes

## VisorCam

Copyright © 2026 jofuentes y colaboradores.

VisorCam es software libre: puedes redistribuirlo y modificarlo bajo los términos de la
**GNU General Public License, versión 3 o (a tu elección) cualquier versión posterior**, publicada
por la Free Software Foundation. Se distribuye SIN NINGUNA GARANTÍA, ni siquiera la implícita de
COMERCIABILIDAD o IDONEIDAD PARA UN FIN DETERMINADO. Texto completo: [LICENSE](LICENSE).

Se eligió la GPL porque el ejecutable de Windows incluye componentes GPL (x264 y x265, dentro de
FFmpeg) y porque es compatible con el resto de licencias de esta lista.

## Componentes de terceros

Al ejecutar desde el código, `pip` descarga estos paquetes. `VisorCam.exe` los lleva dentro.

| Componente | Versión probada | Licencia | Origen |
|---|---|---|---|
| Qt for Python (PySide6-Essentials, shiboken6) y Qt 6 | 6.12 | LGPL-3.0 | <https://www.qt.io/qt-for-python> |
| PyAV | 19.1 | BSD-3-Clause | <https://github.com/PyAV-Org/PyAV> |
| FFmpeg (incluido en PyAV) | 9.1 | LGPL-3.0 o posterior | <https://ffmpeg.org> |
| x264 y x265 (incluidos en PyAV) | — | GPL-2.0 o posterior | <https://www.videolan.org/developers/x264.html>, <https://www.x265.org> |
| Otras librerías incluidas en PyAV: dav1d, libvpx, libwebp, Opus, SVT-AV1, zlib, FreeType, HarfBuzz, FriBidi, libunibreak, libiconv, libvmaf, libvpl | — | BSD, MIT, LGPL o zlib, según cada una | Ver el proyecto PyAV |
| NumPy | 2.x | BSD-3-Clause (y otras permisivas) | <https://numpy.org> |
| keyring y sus dependencias (jaraco.\*, more-itertools, pywin32-ctypes) | 25.x | MIT / BSD-3-Clause | <https://github.com/jaraco/keyring> |
| Python | 3.12 o superior | PSF License | <https://www.python.org> |
| PyInstaller (cargador del ejecutable) | 6.x | GPL-2.0 con excepción que permite cualquier licencia | <https://pyinstaller.org> |

El texto de la LGPL-3.0 está en [licencias/LGPL-3.0.txt](licencias/LGPL-3.0.txt). La LGPL-3.0
se aplica junto con la GPL-3.0 de [LICENSE](LICENSE). Cada paquete instalado con `pip` incluye
su propio archivo de licencia, en su carpeta `*.dist-info`.

## Cómo cumplir la LGPL con el ejecutable

Las licencias LGPL de Qt y FFmpeg permiten distribuir `VisorCam.exe` siempre que quien lo recibe
pueda usar una versión modificada de esas librerías. En VisorCam se cumple así:

- Todo el código fuente de VisorCam está en este repositorio, bajo la GPL-3.0.
- [empaquetado/VisorCam.spec](empaquetado/VisorCam.spec) y el [README](README.md) explican cómo
  volver a generar el ejecutable con PyInstaller, con las versiones de Qt y FFmpeg que elijas.
- Las versiones exactas aparecen en **Opciones › Acerca de VisorCam**.
- El código fuente de Qt, FFmpeg, x264 y x265 está publicado por sus proyectos, en los enlaces de
  la tabla. Si necesitas la versión exacta incluida en una versión de VisorCam, ábrela como
  incidencia en este repositorio.

## Marcas

Hikvision y Dahua son marcas de sus respectivos dueños. VisorCam es un proyecto independiente: no
está afiliado a esos fabricantes ni cuenta con su respaldo. Solo usa los protocolos estándar
(RTSP) y las interfaces web documentadas de los equipos.
