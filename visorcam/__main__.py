import signal
import sys

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtWidgets import QApplication

from . import __version__
from .modelo import Config
from .nucleo import Nucleo
from .ventana import ESTILO, VentanaPrincipal, icono_disposicion


def diagnostico(destino: str) -> int:
    """`VisorCam --diagnostico informe.txt`: comprueba lo que depende del equipo."""
    import platform

    import av
    import keyring

    lineas = [
        f"VisorCam {__version__} · {platform.platform()}",
        f"Almacén de contraseñas: {keyring.get_keyring().name}",
        f"PyAV {av.__version__} · " + ", ".join(
            f"{c}: {'sí' if c in av.codecs_available else 'NO'}" for c in ("h264", "hevc", "mjpeg")),
        f"Configuración: {Config().ruta}",
    ]
    with open(destino, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")
    return 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--diagnostico":
        return diagnostico(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == "--probar-grabaciones":
        from .prueba_nvr import probar_todos

        return probar_todos(Config(), sys.argv[2])
    app = QApplication(sys.argv)
    app.setApplicationName("VisorCam")
    app.setDesktopFileName("visorcam")
    app.setStyle("Fusion")
    app.setStyleSheet(ESTILO)
    app.setWindowIcon(icono_disposicion("1+5", 64))
    # Botones de los diálogos estándar de Qt en español.
    traductor = QTranslator(app)
    carpeta = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if traductor.load(QLocale("es"), "qtbase", "_", carpeta):
        app.installTranslator(traductor)
    signal.signal(signal.SIGINT, lambda *_: app.closeAllWindows())
    ventana = VentanaPrincipal(Nucleo(Config()))
    ventana.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
