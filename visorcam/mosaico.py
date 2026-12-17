"""Mosaico de cámaras: celdas de vídeo y su disposición."""

from __future__ import annotations

import json
import time

from PySide6.QtCore import QMimeData, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from . import motor
from .modelo import disposicion, disposicion_para
from .nucleo import Nucleo

MIME = "application/x-visorcam-camaras"
ACENTO = QColor("#e8a33d")
FONDO = QColor("#0c0e10")
TEXTO = QColor("#dfe4e8")
TENUE = QColor("#7d8790")
ROJO = QColor("#e5484d")
IMAGEN_VIEJA = 3.0  # segundos sin imagen nueva para avisar


def mime_camaras(claves: list[str]) -> QMimeData:
    datos = QMimeData()
    datos.setData(MIME, json.dumps(claves).encode())
    return datos


class Celda(QWidget):
    def __init__(self, mosaico: "Mosaico"):
        super().__init__(mosaico)
        self.mosaico = mosaico
        self.nucleo = mosaico.nucleo
        self.clave: str | None = None
        self.calidad = "auto"  # auto, principal o secundaria
        self.flujo: motor.Flujo | None = None
        self.pendiente: motor.Flujo | None = None  # sustituto que aún no da imagen
        self.imagen: QImage | None = None
        self._principal = False
        self._t_imagen = 0.0
        self._firma = None
        self._pulsado: QPoint | None = None
        self._destino = False
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    # -- contenido
    def asignar(self, clave: str | None) -> None:
        if clave == self.clave and (clave is None or self.flujo):
            return
        self.soltar()
        self.clave = clave
        self.calidad = "auto"
        self.reiniciar()

    def soltar(self) -> None:
        for f in (self.flujo, self.pendiente):
            if f:
                f.detener()
        self.flujo = self.pendiente = self.imagen = None

    def reiniciar(self) -> None:
        self.soltar()
        if self.clave:
            self._principal = self._quiere_principal()
            self.flujo = self.nucleo.crear_flujo(self.clave, self._principal)
        self.update()

    def _quiere_principal(self) -> bool:
        if self.calidad == "auto":
            return self.mosaico.celda_unica() is self
        return self.calidad == "principal"

    def revisar_calidad(self) -> None:
        """Cambia de stream sin dejar la celda en negro mientras conecta."""
        if not self.flujo or self._quiere_principal() == self._principal:
            return
        self._principal = not self._principal
        if self.pendiente:
            # Aún se veía el stream al que ahora se quiere volver.
            self.pendiente.detener()
            self.pendiente = None
        elif self.flujo.estado == motor.EN_VIVO:
            self.pendiente = self.nucleo.crear_flujo(self.clave, self._principal)
        else:
            self.flujo.detener()
            self.flujo = self.nucleo.crear_flujo(self.clave, self._principal)

    def poner_calidad(self, calidad: str) -> None:
        self.calidad = calidad
        self.revisar_calidad()

    # -- refresco periódico
    def tick(self, visible: bool) -> None:
        if not self.flujo:
            return
        visible = visible and self.isVisible()
        dpr = self.devicePixelRatioF()
        objetivo = (round(self.width() * dpr), round(self.height() * dpr)) if visible else None
        self.flujo.objetivo = objetivo
        if self.pendiente:
            self.pendiente.objetivo = objetivo
            if self.pendiente.hay_imagen:
                self.flujo.detener()
                self.flujo, self.pendiente = self.pendiente, None
        if not visible:
            self._t_imagen = time.monotonic()
            return
        datos = self.flujo.tomar_imagen()
        if datos is not None:
            alto, ancho, _ = datos.shape
            # QImage no copia: PySide conserva la referencia al búfer.
            self.imagen = QImage(
                datos.data, ancho, alto, datos.strides[0], QImage.Format.Format_RGB32
            )
            self._t_imagen = time.monotonic()
        firma = (self.flujo.estado, self.flujo.detalle, self.flujo.info, self._parada(),
                 self._estado_grabacion())
        if datos is not None or firma != self._firma:
            self._firma = firma
            self.update()

    def _parada(self) -> bool:
        return self.imagen is not None and time.monotonic() - self._t_imagen > IMAGEN_VIEJA

    def _estado_grabacion(self) -> str | None:
        g = self.nucleo.grabadores.get(self.clave)
        return g.estado if g else None

    # -- pintura
    def paintEvent(self, _evento) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), FONDO)
        if self.clave is None:
            p.setPen(TENUE)
            if self.width() > 130:
                p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Arrastra una cámara aquí")
        else:
            self._pintar_video(p)
        if self._destino or self.mosaico.seleccionada is self:
            p.setPen(QPen(ACENTO, 3 if self._destino else 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self.rect().adjusted(1, 1, -1, -1))

    def _pintar_video(self, p: QPainter) -> None:
        f = self.flujo
        en_vivo = f is not None and f.estado == motor.EN_VIVO and not self._parada()
        if self.imagen is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(self._hueco(f), self.imagen)
            if not en_vivo:
                # Una imagen congelada no debe confundirse con vídeo en directo.
                p.fillRect(self.rect(), QColor(0, 0, 0, 170))
        if not en_vivo or self.imagen is None:
            if f is None:
                texto = "Cámara no disponible"
            elif f.estado == motor.RECHAZADO:
                texto = f"{f.detalle}\nClic derecho › Reconectar"
            elif f.estado == motor.REINTENTANDO:
                texto = f"{f.detalle}\nReintentando…"
            elif f.estado == motor.EN_VIVO and self.imagen is not None:
                texto = "Imagen detenida"
            else:
                texto = "Conectando…"
            p.setPen(ROJO if f and f.estado == motor.RECHAZADO else TEXTO)
            zona = self.rect().adjusted(8, 8, -8, -24)
            p.drawText(zona, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, texto)

        self._etiqueta(p, self.nucleo.config.nombre_camara(self.clave), abajo=True)
        if f and f.info and en_vivo and self.nucleo.config.ajustes["info"]:
            self._etiqueta(p, f.info, abajo=False)
        rec = self._estado_grabacion()
        if rec:
            grabando = rec == motor.EN_VIVO
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ROJO if grabando else TENUE)
            p.drawEllipse(self.width() - 20, 10, 10, 10)

    def _hueco(self, f) -> QRectF:
        zona = QRectF(self.rect())
        if self.nucleo.config.ajustes["estirar"]:
            return zona
        prop = (f.proporcion if f else 0) or self.imagen.width() / self.imagen.height()
        ancho = min(zona.width(), zona.height() * prop)
        alto = ancho / prop
        return QRectF((zona.width() - ancho) / 2, (zona.height() - alto) / 2, ancho, alto)

    def _etiqueta(self, p: QPainter, texto: str, abajo: bool) -> None:
        fm = p.fontMetrics()
        texto = fm.elidedText(texto, Qt.TextElideMode.ElideRight, max(20, self.width() - 40))
        ancho, alto = fm.horizontalAdvance(texto) + 12, fm.height() + 4
        caja = QRect(4, self.height() - alto - 4 if abajo else 4, ancho, alto)
        p.fillRect(caja, QColor(0, 0, 0, 150))
        p.setPen(TEXTO)
        p.drawText(caja, Qt.AlignmentFlag.AlignCenter, texto)

    # -- ratón
    def mousePressEvent(self, e) -> None:
        self.mosaico.seleccionar(self)
        if e.button() == Qt.MouseButton.LeftButton:
            self._pulsado = e.position().toPoint()

    def mouseReleaseEvent(self, _e) -> None:
        self._pulsado = None

    def mouseMoveEvent(self, e) -> None:
        if self._pulsado is None or not self.clave:
            return
        if (e.position().toPoint() - self._pulsado).manhattanLength() < QApplication.startDragDistance():
            return
        self._pulsado = None
        arrastre = QDrag(self)
        arrastre.setMimeData(mime_camaras([self.clave]))
        arrastre.setPixmap(self.grab().scaledToWidth(160, Qt.TransformationMode.SmoothTransformation))
        arrastre.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, Qt.DropAction.MoveAction)

    def mouseDoubleClickEvent(self, e) -> None:
        self._pulsado = None
        if e.button() == Qt.MouseButton.LeftButton and self.clave:
            self.mosaico.alternar_maximizada(self)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(MIME) and e.source() is not self:
            self._destino = True
            self.update()
            e.acceptProposedAction()

    def dragLeaveEvent(self, _e) -> None:
        self._destino = False
        self.update()

    def dropEvent(self, e) -> None:
        self._destino = False
        self.update()
        origen = e.source()
        if isinstance(origen, Celda):
            self.mosaico.intercambiar(origen, self)
        else:
            self.mosaico.colocar_desde(self, json.loads(bytes(e.mimeData().data(MIME)).decode()))
        e.acceptProposedAction()

    def contextMenuEvent(self, e) -> None:
        if not self.clave:
            return
        n, clave = self.nucleo, self.clave
        menu = QMenu(self)
        maxi = self.mosaico.maximizada is self
        menu.addAction("Volver al mosaico" if maxi else "Ampliar",
                       lambda: self.mosaico.alternar_maximizada(self))
        menu.addSeparator()
        menu.addAction("Capturar imagen", self.capturar)
        menu.addAction("Detener grabación" if clave in n.grabadores else "Grabar",
                       lambda: n.alternar_grabacion(clave))
        if n.tiene_grabaciones(clave):
            menu.addAction("Ver grabaciones…", lambda: n.ver_grabaciones.emit(clave))
        sub = menu.addMenu("Calidad")
        for valor, texto in (("auto", "Automática"), ("principal", "Alta (stream principal)"),
                             ("secundaria", "Baja (substream)")):
            a = sub.addAction(texto, lambda v=valor: self.poner_calidad(v))
            a.setCheckable(True)
            a.setChecked(self.calidad == valor)
        menu.addSeparator()
        menu.addAction("Reconectar", lambda: n.reconectar(clave.split("/")[0]))
        menu.addAction("Quitar del mosaico", self.mosaico.quitar_seleccionada)
        menu.exec(e.globalPos())

    def capturar(self) -> None:
        if self.clave:
            self.nucleo.capturar(self.clave, self.flujo)


class Mosaico(QWidget):
    cambiado = Signal()

    def __init__(self, nucleo: Nucleo, parent: QWidget | None = None):
        super().__init__(parent)
        self.nucleo = nucleo
        self.celdas: list[Celda] = []
        self.nombre = ""
        self.maximizada: Celda | None = None
        self.seleccionada: Celda | None = None
        self._sobrantes: list[str] = []  # cámaras que no caben en la disposición actual
        self.setMinimumSize(240, 160)
        self.poner_disposicion("2x2")
        nucleo.dispositivo_reiniciado.connect(self._dispositivo_reiniciado)
        nucleo.ajustes_cambiados.connect(self._repintar)
        nucleo.dispositivos_cambiados.connect(self._repintar)
        self._reloj = QTimer(self, interval=16, timeout=self._tick)
        self._reloj.setTimerType(Qt.TimerType.PreciseTimer)
        self._reloj.start()

    def _tick(self) -> None:
        visible = self.isVisible() and not self.window().isMinimized()
        for c in self.celdas:
            c.tick(visible)

    def _repintar(self) -> None:
        for c in self.celdas:
            c.update()

    def detener(self) -> None:
        self._reloj.stop()
        for c in self.celdas:
            c.soltar()

    # -- disposición
    def celda_unica(self) -> Celda | None:
        """La celda que ocupa todo el mosaico, si la hay: merece el stream principal."""
        if self.maximizada:
            return self.maximizada
        return self.celdas[0] if len(self.celdas) == 1 else None

    def poner_disposicion(self, nombre: str) -> None:
        n = len(disposicion(nombre)[2])
        self.maximizada = None
        self.nombre = nombre
        if any(c.clave for c in self.celdas[n:]):
            # Al reducir, las cámaras se compactan al principio antes de descartar.
            self.celdas.sort(key=lambda c: c.clave is None)
        quitadas, self.celdas = self.celdas[n:], self.celdas[:n]
        self._sobrantes = [c.clave for c in quitadas if c.clave] + self._sobrantes
        for c in quitadas:
            if self.seleccionada is c:
                self.seleccionada = None
            c.soltar()
            c.hide()
            c.deleteLater()
        while len(self.celdas) < n:
            celda = Celda(self)
            self.celdas.append(celda)
            if self._sobrantes:
                celda.asignar(self._sobrantes.pop(0))
        self._colocar()
        self.cambiado.emit()

    def _colocar(self) -> None:
        filas, cols, rects = disposicion(self.nombre)
        w, h, sep = self.width() + 2, self.height() + 2, 2
        for celda, (f, c, alto, ancho) in zip(self.celdas, rects):
            if self.maximizada:
                celda.setGeometry(self.rect())
                celda.setVisible(celda is self.maximizada)
            else:
                x0, x1 = w * c // cols, w * (c + ancho) // cols
                y0, y1 = h * f // filas, h * (f + alto) // filas
                celda.setGeometry(x0, y0, x1 - x0 - sep, y1 - y0 - sep)
                celda.show()
            celda.revisar_calidad()

    def resizeEvent(self, _e) -> None:
        self._colocar()

    def alternar_maximizada(self, celda: Celda) -> None:
        self.maximizada = None if self.maximizada else celda
        self._colocar()

    # -- cámaras
    def seleccionar(self, celda: Celda | None) -> None:
        anterior, self.seleccionada = self.seleccionada, celda
        for c in (anterior, celda):
            if c:
                c.update()
        self.cambiado.emit()

    def colocar(self, clave: str) -> None:
        """Doble clic en la lista: celda seleccionada si está libre, o la primera libre."""
        for c in self.celdas:
            if c.clave == clave:
                self.seleccionar(c)
                return
        if self.maximizada:
            self.alternar_maximizada(self.maximizada)
        sel = self.seleccionada
        libre = next((c for c in self.celdas if not c.clave), None)
        destino = sel if sel and not sel.clave else libre or sel or self.celdas[0]
        destino.asignar(clave)
        self.seleccionar(destino)

    def colocar_desde(self, celda: Celda, claves: list[str]) -> None:
        """Suelta una o varias cámaras; varias rellenan desde la celda indicada."""
        claves = [k for k in claves if self.nucleo.config.camara(k)]
        if self.maximizada:
            claves = claves[:1]
        i = self.celdas.index(celda)
        for destino, clave in zip(self.celdas[i:], claves):
            destino.asignar(clave)
        self.seleccionar(celda)

    def mostrar_todas(self, claves: list[str]) -> None:
        self.cargar({"disposicion": disposicion_para(len(claves)), "celdas": claves})

    def intercambiar(self, a: Celda, b: Celda) -> None:
        if a.mosaico is b.mosaico:
            # Se mueven los widgets, así los streams no se cortan.
            i, j = self.celdas.index(a), self.celdas.index(b)
            self.celdas[i], self.celdas[j] = b, a
            self._colocar()
            self.seleccionar(a)
        else:
            ka, kb = a.clave, b.clave
            a.asignar(kb)
            b.asignar(ka)
            a.mosaico.cambiado.emit()
            self.seleccionar(b)

    def quitar_seleccionada(self) -> None:
        if self.seleccionada:
            if self.maximizada:
                self.alternar_maximizada(self.maximizada)
            self.seleccionada.asignar(None)
            self.cambiado.emit()

    def vaciar(self) -> None:
        self.cargar({"disposicion": self.nombre, "celdas": []})

    def _dispositivo_reiniciado(self, disp_id: str) -> None:
        self._sobrantes = [k for k in self._sobrantes if self.nucleo.config.camara(k)]
        for c in self.celdas:
            if c.clave and c.clave.split("/")[0] == disp_id:
                if self.nucleo.config.camara(c.clave):
                    c.reiniciar()
                else:
                    if self.maximizada is c:
                        self.alternar_maximizada(c)
                    c.asignar(None)

    # -- vistas
    def exportar(self) -> dict:
        return {"disposicion": self.nombre, "celdas": [c.clave for c in self.celdas]}

    def cargar(self, vista: dict) -> None:
        claves = [k if self.nucleo.config.camara(k) else None for k in vista.get("celdas", [])]
        self._sobrantes = []
        try:
            self.poner_disposicion(vista.get("disposicion", "2x2"))
        except ValueError:
            self.poner_disposicion("2x2")
        self._sobrantes = []
        # Las cámaras que ya se veían conservan su stream aunque cambien de sitio.
        previas = list(self.celdas)
        nuevas: list[Celda | None] = [None] * len(previas)
        claves = (claves + [None] * len(previas))[: len(previas)]
        for i, k in enumerate(claves):
            igual = next((c for c in previas if k and c.clave == k), None)
            if igual:
                nuevas[i] = igual
                previas.remove(igual)
        for i, k in enumerate(claves):
            if nuevas[i] is None:
                nuevas[i] = previas.pop(0)
                nuevas[i].asignar(k)
        self.celdas = nuevas
        self._colocar()
        self.cambiado.emit()
