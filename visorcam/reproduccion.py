"""Ventana para ver lo grabado en el NVR: calendario, línea de tiempo y vídeo."""

from __future__ import annotations

import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QImage, QKeySequence, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QHBoxLayout, QLabel, QMainWindow, QProgressBar, QPushButton, QTimeEdit,
    QVBoxLayout, QWidget,
)

from . import motor
from .grabaciones import TERMINADO, Reproductor, Tramo, Web, buscar_dia, tramo_desde, unir
from .mosaico import ACENTO, FONDO, ROJO, TENUE, TEXTO
from .nucleo import Nucleo

DIA = 86400.0
GRABADO = QColor("#3f7f9e")
MARCA = QColor("#f2c14e")


def hhmmss(segundos: float) -> str:
    s = int(min(max(segundos, 0), DIA - 1))
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}"


class LineaTiempo(QWidget):
    """Las 24 horas del día. Clic o arrastre para ir a una hora; rueda para acercar."""

    elegido = Signal(float)  # segundos desde medianoche

    def __init__(self):
        super().__init__()
        self.tramos: list[tuple[float, float]] = []
        self.cursor: float | None = None
        self.marcas: tuple[float | None, float | None] = (None, None)  # fragmento elegido
        self.desde, self.hasta = 0.0, DIA
        self._raton: float | None = None
        self._arrastrando = False
        self.setFixedHeight(58)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Clic: ir a esa hora · Rueda: acercar o alejar")

    def poner_tramos(self, tramos: list[tuple[float, float]]) -> None:
        self.tramos = tramos
        self.update()

    def poner_marcas(self, inicio: float | None, fin: float | None) -> None:
        self.marcas = (inicio, fin)
        self.update()

    def poner_cursor(self, segundos: float | None) -> None:
        if segundos == self.cursor:
            return
        self.cursor = segundos
        if segundos is not None and not self._arrastrando and not self.desde <= segundos <= self.hasta:
            self._encuadrar(segundos - (self.hasta - self.desde) * 0.1, self.hasta - self.desde)
        self.update()

    def ver_todo(self) -> None:
        self._encuadrar(0, DIA)

    def _encuadrar(self, desde: float, ancho: float) -> None:
        ancho = min(max(ancho, 600.0), DIA)
        self.desde = min(max(desde, 0.0), DIA - ancho)
        self.hasta = self.desde + ancho
        self.update()

    def _x(self, s: float) -> float:
        return (s - self.desde) / (self.hasta - self.desde) * self.width()

    def _s(self, x: float) -> float:
        s = self.desde + x / max(1, self.width()) * (self.hasta - self.desde)
        return min(max(s, 0.0), DIA - 1)

    def wheelEvent(self, e) -> None:
        pasos = e.angleDelta().y() / 120
        if pasos:
            ancla = self._s(e.position().x())
            ancho = min(max((self.hasta - self.desde) * 0.75 ** pasos, 600.0), DIA)
            self._encuadrar(ancla - ancho * e.position().x() / max(1, self.width()), ancho)
        e.accept()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._arrastrando = True
            self._mover(e)

    def mouseMoveEvent(self, e) -> None:
        self._mover(e)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self._arrastrando:
            self._arrastrando = False
            self.elegido.emit(self._s(e.position().x()))

    def leaveEvent(self, _e) -> None:
        self._raton = None
        self.update()

    def _mover(self, e) -> None:
        self._raton = e.position().x()
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), FONDO)
        barra = QRectF(0, 24, self.width(), 20)
        p.fillRect(barra, QColor("#20262b"))
        for a, b in self.tramos:
            if b > self.desde and a < self.hasta:
                x0, x1 = max(0.0, self._x(a)), min(float(self.width()), self._x(b))
                p.fillRect(QRectF(x0, barra.top(), max(1.0, x1 - x0), barra.height()), GRABADO)
        a, b = self.marcas
        if a is not None and b is not None and b > self.desde and a < self.hasta:
            x0, x1 = max(0.0, self._x(a)), min(float(self.width()), self._x(b))
            p.fillRect(QRectF(x0, barra.top(), max(1.0, x1 - x0), barra.height()), QColor(242, 193, 78, 110))
        for s, lado in ((a, 1), (b, -1)):
            if s is not None and self.desde <= s <= self.hasta:
                x = self._x(s)
                p.fillRect(QRectF(x - 1, barra.top() - 2, 2, barra.height() + 4), MARCA)
                p.fillRect(QRectF(min(x, x + 6 * lado), barra.top() - 2, 6, 3), MARCA)
        por_segundo = self.width() / (self.hasta - self.desde)
        paso = next((s for s in (60, 300, 600, 1800, 3600, 7200, 10800, 21600) if s * por_segundo >= 52), 21600)
        s = -(-self.desde // paso) * paso
        while s <= self.hasta:
            x = self._x(s)
            p.setPen(QColor(255, 255, 255, 45))
            p.drawLine(QPointF(x, barra.top()), QPointF(x, barra.bottom()))
            caja = QRectF(min(max(x - 25, 0), self.width() - 50), 4, 50, 18)
            p.setPen(TENUE)
            p.drawText(caja, Qt.AlignmentFlag.AlignCenter, "24:00" if s >= DIA else hhmmss(s)[:5])
            s += paso
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.cursor is not None and self.desde <= self.cursor <= self.hasta:
            x = self._x(self.cursor)
            p.setPen(QPen(ACENTO, 2))
            p.drawLine(QPointF(x, barra.top() - 2), QPointF(x, self.height()))
            p.setBrush(ACENTO)
            p.drawPolygon(QPolygonF([QPointF(x - 5, self.height()), QPointF(x + 5, self.height()),
                                     QPointF(x, self.height() - 8)]))
        if self._raton is not None:
            p.setPen(QPen(TEXTO, 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(self._raton, barra.top()), QPointF(self._raton, barra.bottom()))
            caja = QRectF(min(max(self._raton - 32, 0), self.width() - 64), 2, 64, 20)
            p.fillRect(caja, QColor("#343b42"))
            p.setPen(TEXTO)
            p.drawText(caja, Qt.AlignmentFlag.AlignCenter, hhmmss(self._s(self._raton)))


class Pantalla(QWidget):
    def __init__(self):
        super().__init__()
        self.imagen: QImage | None = None
        self.proporcion = 0.0
        self.texto, self.error = "", False
        self.setMinimumSize(320, 180)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def mensaje(self, texto: str, error: bool = False) -> None:
        if (texto, error) != (self.texto, self.error):
            self.texto, self.error = texto, error
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), FONDO)
        if self.imagen is not None:
            prop = self.proporcion or self.imagen.width() / self.imagen.height()
            ancho = min(self.width(), self.height() * prop)
            alto = ancho / prop
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(QRectF((self.width() - ancho) / 2, (self.height() - alto) / 2, ancho, alto), self.imagen)
        if self.texto:
            if self.imagen is not None:
                p.fillRect(self.rect(), QColor(0, 0, 0, 150))
            p.setPen(ROJO if self.error else TEXTO)
            p.drawText(self.rect().adjusted(16, 16, -16, -16),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.texto)


class VentanaGrabaciones(QMainWindow):
    def __init__(self, nucleo: Nucleo, clave: str, dia: date | None = None):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.nucleo = nucleo
        self.dia = dia or date.today()
        self.clave = clave
        self.tramos: list[Tramo] = []
        self.posicion: datetime | None = None
        self.inicio: datetime | None = None
        self.fin: datetime | None = None
        self.rep: Reproductor | None = None
        self._busqueda: list | None = None  # la búsqueda en curso deja aquí su resultado
        # Agrupa pulsaciones seguidas: cada salto abre una sesión en el NVR.
        self._salto = QTimer(self, singleShot=True, interval=300, timeout=self._abrir)
        self._crear()
        self._llenar_camaras()
        nucleo.aviso.connect(self._avisar)
        nucleo.exportacion_terminada.connect(self._exportacion_terminada)
        nucleo.dispositivos_cambiados.connect(self._llenar_camaras)
        nucleo.dispositivo_reiniciado.connect(self._dispositivo_reiniciado)
        self._reloj = QTimer(self, interval=16, timeout=self._tick)
        self._reloj.setTimerType(Qt.TimerType.PreciseTimer)
        self._reloj.start()
        self.resize(1000, 680)
        self.buscar()

    def _crear(self) -> None:
        self.camara = QComboBox(minimumWidth=220)
        self.camara.activated.connect(lambda _i: self.cambiar(clave=self.camara.currentData()))
        self.fecha = QDateEdit(QDate(self.dia), calendarPopup=True, displayFormat="dd/MM/yyyy")
        self.fecha.setKeyboardTracking(False)
        self.fecha.dateChanged.connect(lambda d: self.cambiar(dia=d.toPython()))
        arriba = QHBoxLayout()
        arriba.addWidget(self.camara)
        arriba.addSpacing(12)
        arriba.addWidget(self._boton("Día anterior", lambda: self.fecha.setDate(self.fecha.date().addDays(-1))))
        arriba.addWidget(self.fecha)
        arriba.addWidget(self._boton("Día siguiente", lambda: self.fecha.setDate(self.fecha.date().addDays(1))))
        arriba.addWidget(self._boton("Actualizar", self.buscar, "Volver a consultar lo grabado"))
        arriba.addStretch()

        self.pantalla = Pantalla()
        self.linea = LineaTiempo()
        self.linea.elegido.connect(lambda s: self.ir_a(self._medianoche() + timedelta(seconds=int(s))))

        self.b_play = self._boton("Reproducir", self.alternar, "Espacio")
        self.b_play.setMinimumWidth(100)
        self.hora = QLabel("--:--:--")
        self.hora.setStyleSheet("font-size: 18px; padding: 0 10px;")
        self.ir = QTimeEdit(displayFormat="HH:mm:ss", buttonSymbols=QTimeEdit.ButtonSymbols.NoButtons)
        self.b_ir = self._boton("Ir a la hora", self._ir_a_hora)
        self.b_captura = self._boton("Capturar", self._capturar)
        abajo = QHBoxLayout()
        self.b_saltos = [self._boton(t, lambda s=s: self.saltar(s)) for t, s in
                         (("−1 min", -60), ("−10 s", -10), ("+10 s", 10), ("+1 min", 60))]
        for w in (*self.b_saltos[:2], self.b_play, *self.b_saltos[2:], self.hora):
            abajo.addWidget(w)
        abajo.addStretch()
        for w in (self.ir, self.b_ir, self._boton("Ver 24 h", self.linea.ver_todo), self.b_captura):
            abajo.addWidget(w)

        self.b_inicio = self._boton("Marcar inicio", lambda: self.marcar("inicio"), "I")
        self.b_fin = self._boton("Marcar fin", lambda: self.marcar("fin"), "F")
        self.b_quitar = self._boton("Quitar marcas", self.quitar_marcas)
        self.b_exportar = self._boton("Exportar", self.exportar, "Guarda el fragmento marcado como vídeo MP4")
        self.fragmento = QLabel()
        self.fragmento.setMinimumWidth(1)  # un texto largo no debe ensanchar la ventana
        self.fragmento.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.progreso = QProgressBar(maximum=1000, visible=False, maximumWidth=200)
        pie = QHBoxLayout()
        for w in (self.b_inicio, self.b_fin, self.b_quitar):
            pie.addWidget(w)
        pie.addWidget(self.fragmento, 1)
        for w in (self.progreso, self._boton("Abrir carpeta", self._abrir_carpeta), self.b_exportar):
            pie.addWidget(w)

        centro = QWidget()
        caja = QVBoxLayout(centro)
        caja.setContentsMargins(8, 8, 8, 4)
        caja.addLayout(arriba)
        caja.addWidget(self.pantalla, 1)
        caja.addWidget(self.linea)
        caja.addLayout(abajo)
        caja.addLayout(pie)
        self.setCentralWidget(centro)
        self.statusBar()
        for tecla, f in (("Space", self.alternar), ("Left", lambda: self.saltar(-10)),
                         ("Right", lambda: self.saltar(10)), ("Ctrl+P", self._capturar),
                         ("I", lambda: self.marcar("inicio")), ("F", lambda: self.marcar("fin"))):
            a = QAction(self, shortcut=QKeySequence(tecla))
            a.triggered.connect(f)
            self.addAction(a)

    @staticmethod
    def _boton(texto: str, f, ayuda: str = "") -> QPushButton:
        # Sin foco: así la barra espaciadora siempre reproduce o pausa.
        b = QPushButton(texto, toolTip=ayuda, focusPolicy=Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda: f())
        return b

    def _avisar(self, texto: str) -> None:
        self.statusBar().showMessage(texto, 10000)

    def _medianoche(self) -> datetime:
        return datetime(self.dia.year, self.dia.month, self.dia.day)

    # -- cámara y día
    def _llenar_camaras(self) -> None:
        cfg = self.nucleo.config
        self.camara.clear()
        for d in sorted(cfg.dispositivos.values(), key=lambda d: d.nombre.casefold()):
            if d.tiene_grabaciones:
                for k in self.nucleo.camaras(d.id):
                    self.camara.addItem(cfg.nombre_camara(k), k)
        self.camara.setCurrentIndex(self.camara.findData(self.clave))
        self.setWindowTitle(f"Grabaciones · {cfg.nombre_camara(self.clave)}")

    def _dispositivo_reiniciado(self, disp_id: str) -> None:
        if self.clave.split("/")[0] != disp_id:
            return
        cam = self.nucleo.config.camara(self.clave)
        if cam and cam[0].tiene_grabaciones:
            self.buscar()
        else:
            self.close()

    def cambiar(self, clave: str | None = None, dia: date | None = None) -> None:
        """Otra cámara u otro día, conservando la hora que se estaba viendo."""
        hora = self.posicion.time() if self.posicion else None
        self.clave, self.dia = clave or self.clave, dia or self.dia
        if dia:
            self.quitar_marcas()
        if clave:
            self.setWindowTitle(f"Grabaciones · {self.nucleo.config.nombre_camara(clave)}")
        self.posicion = datetime.combine(self.dia, hora) if hora else None
        self.pantalla.imagen = None
        self.buscar()

    def buscar(self) -> None:
        """Consulta al equipo en otro hilo; `_tick` recoge el resultado."""
        self._parar()
        self.tramos = []
        self.linea.poner_tramos([])
        self._busqueda = resultado = []
        disp, canal = self.nucleo.config.camara(self.clave)
        web = Web(disp, self.nucleo.config.clave(disp.id), self.nucleo.acceso(disp))
        dia = self.dia

        def trabajo():
            try:
                resultado.append(buscar_dia(web, canal, dia))
            except Exception as e:
                resultado.append(motor.clasificar(e))

        threading.Thread(target=trabajo, daemon=True).start()
        self.pantalla.mensaje("Buscando grabaciones…")
        self._botones()

    def _recoger_busqueda(self) -> None:
        r, self._busqueda = self._busqueda[0], None
        if isinstance(r, motor.Fallo):
            self.pantalla.mensaje(str(r), True)
        elif not r:
            self.pantalla.mensaje("No hay grabaciones de esta cámara en ese día")
        else:
            self.tramos, base = r, self._medianoche()
            self.linea.poner_tramos(
                [((t.inicio - base).total_seconds(), (t.fin - base).total_seconds()) for t in r])
            if self.posicion:
                self.pantalla.mensaje("En pausa")
            else:
                self.pantalla.mensaje("Elige una hora en la línea de tiempo")
        self._botones()

    # -- reproducción
    def _parar(self) -> None:
        self._salto.stop()
        if self.rep:
            self.rep.detener()
            self.posicion = self.rep.posicion
            self.rep = None

    def ir_a(self, momento: datetime) -> None:
        if not self.tramos:
            return
        self._parar()
        base = self._medianoche()
        momento = min(max(momento, base), base + timedelta(seconds=DIA - 1))
        tramo = tramo_desde(self.tramos, momento)
        if tramo is None:
            self._avisar("No hay nada grabado después de esa hora")
            # Cerca del final del último tramo, para no dejar la ventana sin nada que ver.
            momento = max(self.tramos[-1].inicio, self.tramos[-1].fin - timedelta(seconds=30))
        elif momento < tramo.inicio:
            self._avisar(f"A esa hora no hay grabación: se salta a las {tramo.inicio:%H:%M:%S}")
            momento = tramo.inicio
        self.posicion = momento
        self.pantalla.mensaje("Cargando…")
        self._salto.start()
        self._botones()

    def _abrir(self) -> None:
        self.rep = self.nucleo.crear_reproductor(self.clave, self.tramos, self.posicion)
        self._botones()

    def alternar(self) -> None:
        if self.rep or self._salto.isActive():
            self._parar()
            self.pantalla.mensaje("En pausa")
            self._botones()
        elif self.tramos:
            self.ir_a(self.posicion or self.tramos[0].inicio)

    def saltar(self, segundos: int) -> None:
        actual = self.rep.posicion if self.rep else self.posicion
        if actual:
            self.ir_a(actual + timedelta(seconds=segundos))

    def _ir_a_hora(self) -> None:
        self.ir_a(datetime.combine(self.dia, self.ir.time().toPython()))

    def _capturar(self) -> None:
        if self.rep:
            self.nucleo.capturar(self.clave, self.rep, self.rep.posicion)

    # -- exportación
    def marcar(self, cual: str) -> None:
        actual = self.rep.posicion if self.rep else self.posicion
        if not actual:
            return
        setattr(self, cual, actual.replace(microsecond=0))
        if self.inicio and self.fin and self.fin <= self.inicio:
            setattr(self, "fin" if cual == "inicio" else "inicio", None)
            self._avisar("El fin debe ser posterior al inicio: marca de nuevo el otro extremo")
        self._mostrar_marcas()

    def quitar_marcas(self) -> None:
        self.inicio = self.fin = None
        self._mostrar_marcas()

    def _mostrar_marcas(self) -> None:
        base = self._medianoche()
        self.linea.poner_marcas(*((m - base).total_seconds() if m else None for m in (self.inicio, self.fin)))
        textos = [f"{n} {m:%H:%M:%S}" for n, m in (("Inicio", self.inicio), ("Fin", self.fin)) if m]
        if self.inicio and self.fin:
            textos.append(f"Duración {hhmmss((self.fin - self.inicio).total_seconds())}")
        self._anotar("   ".join(textos))
        self._botones()

    def _anotar(self, texto: str) -> None:
        self.fragmento.setText(texto)
        self.fragmento.setToolTip(texto)

    def exportar(self) -> None:
        if self.nucleo.exportador:
            self.nucleo.cancelar_exportacion()
            return
        if not (self.inicio and self.fin):
            return
        if not unir(self.tramos, self.inicio, self.fin):
            self._avisar("No hay nada grabado entre esas dos horas")
            return
        self.nucleo.exportar(self.clave, self.tramos, self.inicio, self.fin)
        self._avisar("Exportando al ritmo del NVR: puede tardar lo que dura el fragmento. Puedes seguir usando el visor")
        self._botones()

    def _exportacion_terminada(self, texto: str) -> None:
        self._anotar(texto)
        self._botones()

    def _abrir_carpeta(self) -> None:
        carpeta = Path(self.nucleo.config.ajustes["carpeta"]) / "Exportaciones"
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
        except OSError:
            self._avisar(f"No se puede crear la carpeta {carpeta}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(carpeta)))

    def _botones(self) -> None:
        hay = bool(self.tramos)
        self.b_play.setText("Pausar" if self.rep or self._salto.isActive() else "Reproducir")
        self.b_play.setEnabled(hay)
        for b in self.b_saltos:
            b.setEnabled(hay and self.posicion is not None)
        self.b_ir.setEnabled(hay)
        self.b_captura.setEnabled(self.rep is not None)
        self.b_inicio.setEnabled(hay and self.posicion is not None)
        self.b_fin.setEnabled(hay and self.posicion is not None)
        self.b_quitar.setEnabled(bool(self.inicio or self.fin))
        exportando = self.nucleo.exportador is not None
        self.b_exportar.setText("Cancelar exportación" if exportando else "Exportar")
        self.b_exportar.setEnabled(exportando or bool(hay and self.inicio and self.fin))

    def _tick(self) -> None:
        if self._busqueda:
            self._recoger_busqueda()
        e = self.nucleo.exportador
        if self.progreso.isHidden() == (e is not None):  # pudo empezar en otra ventana
            self.progreso.setVisible(e is not None)
            self._botones()
        if e:
            self.progreso.setValue(round(e.avance * 1000))
        r = self.rep
        if r:
            dpr = self.devicePixelRatioF()
            r.objetivo = (round(self.pantalla.width() * dpr), round(self.pantalla.height() * dpr))
            datos = r.tomar_imagen()
            if datos is not None:
                alto, ancho, _ = datos.shape
                self.pantalla.imagen = QImage(datos.data, ancho, alto, datos.strides[0],
                                              QImage.Format.Format_RGB32)
                self.pantalla.proporcion = r.proporcion
                self.pantalla.update()
            self.posicion = r.posicion
            if r.estado == motor.EN_VIVO:
                self.pantalla.mensaje("")
            elif r.estado == motor.REINTENTANDO:
                self.pantalla.mensaje(f"{r.detalle}\nReintentando…")
            elif r.estado in (motor.RECHAZADO, motor.DETENIDO, TERMINADO):
                self.rep = None
                fin = r.estado == TERMINADO
                self.pantalla.mensaje("Fin de las grabaciones de este día" if fin else r.detalle, not fin)
                self._botones()
        if self.posicion:
            s = (self.posicion - self._medianoche()).total_seconds()
            self.hora.setText(hhmmss(s))
            self.linea.poner_cursor(min(s, DIA))
        else:
            self.hora.setText("--:--:--")
            self.linea.poner_cursor(None)

    def closeEvent(self, e) -> None:
        self._reloj.stop()
        self._parar()
        super().closeEvent(e)
