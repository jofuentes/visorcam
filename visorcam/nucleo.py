"""Estado compartido por todas las ventanas: configuración, accesos y grabaciones."""

from __future__ import annotations

import gc
import os
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from .grabaciones import ESCALA_EXPORTAR, Exportador, Reproductor, Sincronia, Tramo
from .modelo import Config, Dispositivo, clave_camara
from .motor import DETENIDO, RECHAZADO, Acceso, Flujo, Fuente, Grabador, nombre_seguro, ruta_libre


class Nucleo(QObject):
    aviso = Signal(str)
    dispositivos_cambiados = Signal()
    dispositivo_reiniciado = Signal(str)
    vistas_cambiadas = Signal()
    ajustes_cambiados = Signal()
    grabaciones_cambiadas = Signal()
    ver_grabaciones = Signal(str)
    exportacion_terminada = Signal(str)

    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.accesos: dict[str, Acceso] = {}
        self.grabadores: dict[str, Grabador] = {}
        self.exportador: Exportador | None = None  # uno a la vez: ocupa una sesión del NVR
        self._cerrando: list[Grabador | Exportador] = []
        self._reloj = QTimer(self, interval=1000, timeout=self._revisar_grabaciones)
        self._reloj.start()
        # El recolector de Python actúa en el hilo que esté corriendo. Si uno de
        # vídeo destruye una ventana ya cerrada, Qt cierra el programa de golpe:
        # se desactiva y se llama solo desde el hilo de la interfaz.
        gc.disable()
        self._vueltas = 0
        self._limpieza = QTimer(self, interval=1000, timeout=self._recolectar)
        self._limpieza.start()

    def _recolectar(self) -> None:
        self._vueltas += 1
        gc.collect(2 if self._vueltas % 60 == 0 else 1 if self._vueltas % 10 == 0 else 0)

    def guardar(self) -> None:
        try:
            self.config.guardar()
        except OSError as e:
            self.aviso.emit(f"No se pudo guardar la configuración: {e.strerror}")

    def ajuste(self, nombre: str, valor) -> None:
        self.config.ajustes[nombre] = valor
        self.guardar()
        self.ajustes_cambiados.emit()

    # -- streams
    def acceso(self, disp: Dispositivo) -> Acceso:
        return self.accesos.setdefault(disp.id, Acceso())

    def _fuente(self, clave: str, principal: bool) -> tuple[Fuente, Acceso] | None:
        cam = self.config.camara(clave)
        if not cam:
            return None
        disp, canal = cam
        secreto = self.config.clave(disp.id)
        urls = [disp.url(canal, principal, secreto), disp.url(canal, True, secreto)]
        fuente = Fuente(
            urls=list(dict.fromkeys(urls)),
            transporte=disp.transporte,
            # La GPU compensa en streams grandes; en substreams sobra la CPU.
            gpu=principal and self.config.ajustes["gpu"],
            hilos=min(4, os.cpu_count() or 1) if principal else 1,
        )
        return fuente, self.acceso(disp)

    def crear_flujo(self, clave: str, principal: bool) -> Flujo | None:
        par = self._fuente(clave, principal)
        if not par:
            return None
        flujo = Flujo(*par)
        flujo.start()
        return flujo

    def crear_reproductor(self, clave: str, tramos: list[Tramo], momento: datetime,
                          sincro: Sincronia | None = None) -> Reproductor:
        disp, canal = self.config.camara(clave)
        secreto = self.config.clave(disp.id)
        rep = Reproductor(*self._fuente(clave, True),
                          lambda ini, fin: disp.url_grabacion(canal, secreto, ini, fin), tramos, momento, sincro)
        rep.start()
        return rep

    def exportar(self, clave: str, tramos: list[Tramo], inicio: datetime, fin: datetime) -> None:
        if self.exportador:
            return
        disp, canal = self.config.camara(clave)
        secreto = self.config.clave(disp.id)
        self._exporta_de = disp.id
        self.exportador = Exportador(
            Fuente([], disp.transporte), self.acceso(disp),
            lambda a, b: disp.url_grabacion(canal, secreto, a, b), tramos, inicio, fin,
            Path(self.config.ajustes["carpeta"]) / "Exportaciones", self.config.nombre_camara(clave),
            # Solo comprobado en Hikvision; en Dahua se exporta a velocidad normal.
            ESCALA_EXPORTAR if disp.marca == "hikvision" else 1)
        self.exportador.start()

    def cancelar_exportacion(self) -> None:
        e, self.exportador = self.exportador, None
        if e:
            e.detener()
            self._cerrando.append(e)
            self.exportacion_terminada.emit("Exportación cancelada")

    def _revisar_exportacion(self) -> None:
        e = self.exportador
        if e and not e.is_alive():
            self.exportador = None
            self.aviso.emit(e.resumen)
            self.exportacion_terminada.emit(e.resumen)

    def tiene_grabaciones(self, clave: str | None) -> bool:
        cam = self.config.camara(clave)
        return bool(cam and cam[0].tiene_grabaciones)

    def reconectar(self, disp_id: str) -> None:
        """Olvida el estado de acceso y reinicia todo lo del dispositivo."""
        self.accesos[disp_id] = Acceso()
        for clave in [k for k in self.grabadores if k.split("/")[0] == disp_id]:
            self.detener_grabacion(clave)
            self.grabar(clave)
        self.dispositivo_reiniciado.emit(disp_id)

    # -- dispositivos
    def guardar_dispositivo(self, disp: Dispositivo, clave: str | None) -> bool:
        """Alta o edición. Devuelve False si la contraseña quedó en texto plano."""
        seguro = True
        self.config.dispositivos[disp.id] = disp
        if clave is not None:
            seguro = self.config.poner_clave(disp.id, clave)
        self.guardar()
        self.reconectar(disp.id)
        self.dispositivos_cambiados.emit()
        return seguro

    def eliminar_dispositivo(self, disp_id: str) -> None:
        for clave in [k for k in self.grabadores if k.split("/")[0] == disp_id]:
            self.detener_grabacion(clave)
        if self.exportador and self._exporta_de == disp_id:
            self.cancelar_exportacion()
        self.config.borrar_dispositivo(disp_id)
        self.accesos.pop(disp_id, None)
        self.guardar()
        self.dispositivo_reiniciado.emit(disp_id)
        self.dispositivos_cambiados.emit()

    def camaras(self, disp_id: str) -> list[str]:
        disp = self.config.dispositivos[disp_id]
        return [clave_camara(disp_id, c) for c in range(1, disp.canales + 1)]

    # -- capturas y grabaciones
    def capturar(self, clave: str, flujo: Flujo | None, momento: datetime | None = None) -> None:
        rgb = flujo.captura() if flujo else None
        if rgb is None:
            self.aviso.emit("No hay imagen que capturar")
            return
        alto, ancho, _ = rgb.shape
        imagen = QImage(rgb.data, ancho, alto, rgb.strides[0], QImage.Format.Format_RGB888)
        carpeta = Path(self.config.ajustes["carpeta"]) / "Capturas"
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            ruta = ruta_libre(carpeta, nombre_seguro(self.config.nombre_camara(clave)), "jpg", momento)
            correcto = imagen.save(str(ruta), "JPG", 92)
        except OSError:
            correcto = False
        self.aviso.emit(f"Captura guardada: {ruta}" if correcto else "No se pudo guardar la captura")

    def grabar(self, clave: str) -> None:
        par = self._fuente(clave, True)
        if not par or clave in self.grabadores:
            return
        carpeta = Path(self.config.ajustes["carpeta"]) / "Grabaciones"
        g = Grabador(*par, carpeta, self.config.nombre_camara(clave))
        self.grabadores[clave] = g
        g.start()
        self.grabaciones_cambiadas.emit()

    def detener_grabacion(self, clave: str) -> None:
        g = self.grabadores.pop(clave, None)
        if not g:
            return
        g.detener()
        self._cerrando.append(g)
        if g.archivos:
            self.aviso.emit(f"Grabación guardada: {g.archivos[-1]}")
        else:
            self.aviso.emit("Grabación detenida sin haber recibido vídeo")
        self.grabaciones_cambiadas.emit()

    def alternar_grabacion(self, clave: str) -> None:
        if clave in self.grabadores:
            self.detener_grabacion(clave)
        else:
            self.grabar(clave)

    def _revisar_grabaciones(self) -> None:
        self._revisar_exportacion()
        self._cerrando = [g for g in self._cerrando if g.is_alive()]
        for clave, g in list(self.grabadores.items()):
            if g.estado in (DETENIDO, RECHAZADO):
                del self.grabadores[clave]
                nombre = self.config.nombre_camara(clave)
                self.aviso.emit(f"Se detuvo la grabación de {nombre}: {g.detalle}")
                self.grabaciones_cambiadas.emit()

    def cerrar(self) -> None:
        """Cierra los archivos de grabación antes de salir."""
        self.cancelar_exportacion()
        hilos = [*self.grabadores.values(), *self._cerrando]
        for g in hilos:
            g.detener()
        limite = time.monotonic() + 10
        for g in hilos:
            g.join(max(0.0, limite - time.monotonic()))
