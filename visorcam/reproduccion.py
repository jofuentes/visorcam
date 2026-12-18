"""Ventana para ver lo grabado en el NVR: calendario, línea de tiempo y vídeo de hasta 4 cámaras."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QImage, QKeySequence, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QGridLayout, QHBoxLayout, QLabel, QMainWindow, QMenu, QProgressBar, QPushButton, QTimeEdit,
    QVBoxLayout, QWidget,
)

from . import motor
from .grabaciones import (
    ESPERANDO, TERMINADO, VELOCIDADES, Reproductor, Sincronia, Tramo, Web, buscar_dia, movimiento_dia, recortar, tramo_desde, unir,
)
from .mosaico import ACENTO, FONDO, ROJO, TENUE, TEXTO
from .nucleo import Nucleo

DIA = 86400.0
GRABADO = QColor("#3f7f9e")
MARCA = QColor("#f2c14e")
OTRO_CARRIL = QColor("#2b566b")
MOVIMIENTO = QColor("#e0704f")
MAX_VISTAS = 4


def hhmmss(segundos: float) -> str:
    s = int(min(max(segundos, 0), DIA - 1))
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}"


class LineaTiempo(QWidget):
    """Las 24 horas del día. Clic o arrastre para ir a una hora; rueda para acercar."""

    elegido = Signal(float)  # segundos desde medianoche

    def __init__(self):
        super().__init__()
        self.carriles: list[list[tuple[float, float]]] = []  # uno por cámara
        self.carril = 0
        self.movimiento: list[list[tuple[float, float]]] = []  # por carril
        self.cursor: float | None = None
        self.marcas: tuple[float | None, float | None] = (None, None)  # fragmento elegido
        self.desde, self.hasta = 0.0, DIA
        self._raton: float | None = None
        self._arrastrando = False
        self.setFixedHeight(58)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Clic: ir a esa hora · Rueda: acercar o alejar")

    def poner_tramos(self, carriles: list[list[tuple[float, float]]], elegido: int = 0,
                     movimiento: list[list[tuple[float, float]]] | None = None) -> None:
        self.carriles, self.carril, self.movimiento = carriles, elegido, movimiento or []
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
        alto = barra.height() / max(1, len(self.carriles))
        for i, tramos in enumerate(self.carriles):
            color = GRABADO if i == self.carril else OTRO_CARRIL
            y = barra.top() + i * alto
            mov = self.movimiento[i] if i < len(self.movimiento) else []
            for lista, c in ((tramos, color), (mov, MOVIMIENTO)):
                for a, b in lista:
                    if b > self.desde and a < self.hasta:
                        x0, x1 = max(0.0, self._x(a)), min(float(self.width()), self._x(b))
                        p.fillRect(QRectF(x0, y, max(1.0, x1 - x0), alto - (len(self.carriles) > 1)), c)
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
    pulsada = Signal()

    def __init__(self):
        super().__init__()
        self.imagen: QImage | None = None
        self.titulo = ""
        self.marcada = False
        self.proporcion = 0.0
        self.texto, self.error = "", False
        self.setMinimumSize(320, 180)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def mensaje(self, texto: str, error: bool = False) -> None:
        if (texto, error) != (self.texto, self.error):
            self.texto, self.error = texto, error
            self.update()

    def mousePressEvent(self, e) -> None:
        self.pulsada.emit()
        super().mousePressEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), FONDO)
        self._pintar(p)
        if self.titulo:
            ancho = min(p.fontMetrics().horizontalAdvance(self.titulo) + 16, self.width())
            # Abajo: las cámaras suelen imprimir la fecha arriba a la izquierda.
            y = self.height() - 22
            p.fillRect(QRectF(0, y, ancho, 22), QColor(0, 0, 0, 160))
            p.setPen(TEXTO)
            p.drawText(QRectF(8, y, ancho - 8, 22), Qt.AlignmentFlag.AlignVCenter, self.titulo)
        if self.marcada:
            p.setPen(QPen(ACENTO, 2))
            p.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))

    def _pintar(self, p: QPainter) -> None:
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


@dataclass(eq=False)
class Vista:
    """Una cámara de la ventana: su pantalla, lo que grabó ese día y su reproductor."""

    clave: str
    pantalla: Pantalla
    tramos: list[Tramo] = field(default_factory=list)
    rep: Reproductor | None = None
    busqueda: list | None = None  # la búsqueda en curso deja aquí su resultado
    movimiento: list[Tramo] | None = None  # None: aún no se ha consultado
    busca_mov: list | None = None


class VentanaGrabaciones(QMainWindow):
    """Lo grabado de hasta cuatro cámaras, todas a la misma hora."""

    def __init__(self, nucleo: Nucleo, clave: str, dia: date | None = None):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.nucleo = nucleo
        self.dia = dia or date.today()
        self.vistas: list[Vista] = []
        self.sel: Vista | None = None
        self.todos: list[Tramo] = []  # lo grabado por alguna de las cámaras
        self.posicion: datetime | None = None
        self.inicio: datetime | None = None
        self.fin: datetime | None = None
        self.sincro: Sincronia | None = None
        self._seguir = False  # reanudar cuando acaben las búsquedas
        # Registro de alarmas por equipo y día: se lee una vez para todas sus cámaras.
        self._registros: dict[tuple[str, date], dict | Exception] = {}
        self._cerrojo_registros = threading.Lock()
        # Agrupa pulsaciones seguidas: cada salto abre una sesión en el NVR.
        self._salto = QTimer(self, singleShot=True, interval=300, timeout=self._abrir)
        self._crear()
        nucleo.aviso.connect(self._avisar)
        nucleo.exportacion_terminada.connect(self._exportacion_terminada)
        nucleo.dispositivos_cambiados.connect(self._llenar_camaras)
        nucleo.dispositivo_reiniciado.connect(self._dispositivo_reiniciado)
        self._reloj = QTimer(self, interval=16, timeout=self._tick)
        self._reloj.setTimerType(Qt.TimerType.PreciseTimer)
        self._reloj.start()
        self.resize(1000, 680)
        self.agregar(clave)

    # Atajos a la cámara elegida.
    @property
    def clave(self) -> str:
        return self.sel.clave

    @property
    def tramos(self) -> list[Tramo]:
        return self.sel.tramos

    @property
    def rep(self) -> Reproductor | None:
        return self.sel.rep

    @property
    def pantalla(self) -> Pantalla:
        return self.sel.pantalla

    @property
    def _busqueda(self) -> bool | None:
        return True if any(v.busqueda is not None or v.busca_mov is not None for v in self.vistas) else None

    @property
    def reproduciendo(self) -> bool:
        return self.sincro is not None or self._salto.isActive()

    def _crear(self) -> None:
        self.camara = QComboBox(minimumWidth=220, toolTip="Cámara del recuadro seleccionado")
        self.camara.activated.connect(lambda _i: self.cambiar(clave=self.camara.currentData()))
        self.fecha = QDateEdit(QDate(self.dia), calendarPopup=True, displayFormat="dd/MM/yyyy")
        self.fecha.setKeyboardTracking(False)
        self.fecha.dateChanged.connect(lambda d: self.cambiar(dia=d.toPython()))
        self.b_agregar = self._boton("Añadir cámara", self._menu_agregar,
                                     f"Ver otra cámara a la misma hora (hasta {MAX_VISTAS})")
        self.b_retirar = self._boton("Quitar cámara", lambda: self.retirar(self.sel))
        arriba = QHBoxLayout()
        for w in (self.camara, self.b_agregar, self.b_retirar):
            arriba.addWidget(w)
        arriba.addSpacing(12)
        arriba.addWidget(self._boton("Día anterior", lambda: self.fecha.setDate(self.fecha.date().addDays(-1))))
        arriba.addWidget(self.fecha)
        arriba.addWidget(self._boton("Día siguiente", lambda: self.fecha.setDate(self.fecha.date().addDays(1))))
        arriba.addWidget(self._boton("Actualizar", self.buscar, "Volver a consultar lo grabado"))
        self.b_mov = QCheckBox("Solo movimiento (M)", focusPolicy=Qt.FocusPolicy.NoFocus, toolTip=(
            "Reproduce solo los momentos en que el NVR detectó movimiento; en la línea de tiempo salen en naranja"))
        self.b_mov.toggled.connect(self._alternar_movimiento)
        arriba.addSpacing(12)
        arriba.addWidget(self.b_mov)
        arriba.addStretch()

        self.cuadro = QWidget()
        self.rejilla = QGridLayout(self.cuadro)
        self.rejilla.setContentsMargins(0, 0, 0, 0)
        self.rejilla.setSpacing(4)
        self.linea = LineaTiempo()
        self.linea.elegido.connect(lambda s: self.ir_a(self._medianoche() + timedelta(seconds=int(s))))

        self.b_play = self._boton("Reproducir", self.alternar, "Espacio")
        self.b_play.setMinimumWidth(100)
        self.velocidad = QComboBox(toolTip="Velocidad de reproducción ([ y ])", focusPolicy=Qt.FocusPolicy.NoFocus)
        for v in VELOCIDADES:
            self.velocidad.addItem(f"×{v}", v)
        self.velocidad.currentIndexChanged.connect(self._cambiar_velocidad)
        self.hora = QLabel("--:--:--")
        self.hora.setStyleSheet("font-size: 18px; padding: 0 10px;")
        self.ir = QTimeEdit(displayFormat="HH:mm:ss", buttonSymbols=QTimeEdit.ButtonSymbols.NoButtons)
        self.b_ir = self._boton("Ir a la hora", self._ir_a_hora)
        self.b_captura = self._boton("Capturar", self._capturar, "Imagen de la cámara seleccionada")
        abajo = QHBoxLayout()
        self.b_saltos = [self._boton(t, lambda s=s: self.saltar(s)) for t, s in
                         (("−1 min", -60), ("−10 s", -10), ("+10 s", 10), ("+1 min", 60))]
        for w in (*self.b_saltos[:2], self.b_play, *self.b_saltos[2:], self.velocidad, self.hora):
            abajo.addWidget(w)
        abajo.addStretch()
        for w in (self.ir, self.b_ir, self._boton("Ver 24 h", self.linea.ver_todo), self.b_captura):
            abajo.addWidget(w)

        self.b_inicio = self._boton("Marcar inicio", lambda: self.marcar("inicio"), "I")
        self.b_fin = self._boton("Marcar fin", lambda: self.marcar("fin"), "F")
        self.b_quitar = self._boton("Quitar marcas", self.quitar_marcas)
        self.b_exportar = self._boton("Exportar", self.exportar,
                                      "Guarda como vídeo MP4 el fragmento marcado de la cámara seleccionada")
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
        caja.addWidget(self.cuadro, 1)
        caja.addWidget(self.linea)
        caja.addLayout(abajo)
        caja.addLayout(pie)
        self.setCentralWidget(centro)
        self.statusBar()
        for tecla, f in (("Space", self.alternar), ("Left", lambda: self.saltar(-10)),
                         ("Right", lambda: self.saltar(10)), ("Ctrl+P", self._capturar),
                         ("I", lambda: self.marcar("inicio")), ("F", lambda: self.marcar("fin")),
                         ("M", self.b_mov.toggle), ("[", lambda: self._paso_velocidad(-1)), ("]", lambda: self._paso_velocidad(1))):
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

    # -- cámaras
    def _llenar_camaras(self) -> None:
        cfg = self.nucleo.config
        self.camara.clear()
        for k in self._disponibles():
            self.camara.addItem(cfg.nombre_camara(k), k)
        self._rotular()

    def _disponibles(self) -> list[str]:
        cfg = self.nucleo.config
        return [k for d in sorted(cfg.dispositivos.values(), key=lambda d: d.nombre.casefold())
                if d.tiene_grabaciones for k in self.nucleo.camaras(d.id)]

    def _rotular(self) -> None:
        if not self.sel:
            return
        cfg = self.nucleo.config
        self.camara.setCurrentIndex(self.camara.findData(self.clave))
        self.setWindowTitle(f"Grabaciones · {' · '.join(cfg.nombre_camara(v.clave) for v in self.vistas)}")
        varias = len(self.vistas) > 1
        for v in self.vistas:
            v.pantalla.titulo = cfg.nombre_camara(v.clave) if varias else ""
            v.pantalla.marcada = varias and v is self.sel
            v.pantalla.update()

    def _menu_agregar(self) -> None:
        cfg, usadas = self.nucleo.config, {v.clave for v in self.vistas}
        menu = QMenu(self)
        for k in self._disponibles():
            if k not in usadas:
                menu.addAction(cfg.nombre_camara(k), lambda k=k: self.agregar(k))
        menu.exec(self.b_agregar.mapToGlobal(self.b_agregar.rect().bottomLeft()))

    def agregar(self, clave: str) -> None:
        if len(self.vistas) >= MAX_VISTAS or any(v.clave == clave for v in self.vistas):
            return
        v = Vista(clave, Pantalla())
        v.pantalla.pulsada.connect(lambda v=v: self.seleccionar(v))
        self.vistas.append(v)
        self.sel = v
        self._colocar()
        self._llenar_camaras()
        self._buscar([v])

    def retirar(self, v: Vista) -> None:
        if len(self.vistas) < 2:
            return
        if v.rep:
            v.rep.detener()
        self.vistas.remove(v)
        v.pantalla.deleteLater()
        if self.sel is v:
            self.sel = self.vistas[0]
        self._colocar()
        self._rotular()
        self._unir()

    def seleccionar(self, v: Vista) -> None:
        self.sel = v
        self._rotular()
        self._mostrar_tramos()
        self._botones()

    def _colocar(self) -> None:
        for v in self.vistas:
            self.rejilla.removeWidget(v.pantalla)
        columnas = 1 if len(self.vistas) == 1 else 2
        for i, v in enumerate(self.vistas):
            self.rejilla.addWidget(v.pantalla, i // columnas, i % columnas)
        for i in range(2):
            self.rejilla.setRowStretch(i, 1 if i <= (len(self.vistas) - 1) // columnas else 0)
            self.rejilla.setColumnStretch(i, 1 if i < columnas else 0)

    def _dispositivo_reiniciado(self, disp_id: str) -> None:
        afectadas = [v for v in self.vistas if v.clave.split("/")[0] == disp_id]
        for v in afectadas:
            cam = self.nucleo.config.camara(v.clave)
            if not (cam and cam[0].tiene_grabaciones):
                if len(self.vistas) == 1:
                    self.close()
                    return
                self.retirar(v)
        if any(v in self.vistas for v in afectadas):
            self.buscar()

    def cambiar(self, clave: str | None = None, dia: date | None = None) -> None:
        """Otra cámara en el recuadro elegido u otro día, conservando la hora."""
        if clave and clave != self.clave:
            otra = next((v for v in self.vistas if v.clave == clave), None)
            if otra:  # ya está a la vista: solo se elige
                self.seleccionar(otra)
                return
            self._seguir = self._seguir or self.reproduciendo
            if self.sel.rep:
                self.sel.rep.detener()
                self.sel.rep = None
            self.sel.clave = clave
            self.sel.pantalla.imagen = None
            self._rotular()
            self._buscar([self.sel])
        if dia and dia != self.dia:
            self.dia = dia
            self.quitar_marcas()
            if self.posicion:
                self.posicion = datetime.combine(dia, self.posicion.time())
            for v in self.vistas:
                v.pantalla.imagen = None
            self.buscar()

    def buscar(self) -> None:
        with self._cerrojo_registros:
            self._registros.clear()
        self._buscar(self.vistas)

    def _buscar(self, vistas: list[Vista]) -> None:
        """Consulta al equipo en otro hilo; `_tick` recoge el resultado."""
        self._seguir = self._seguir or self.reproduciendo
        if len(vistas) == len(self.vistas):
            self._parar()
        for v in vistas:
            v.tramos, v.movimiento = [], None
            v.busqueda = resultado = []
            disp, canal = self.nucleo.config.camara(v.clave)
            web = Web(disp, self.nucleo.config.clave(disp.id), self.nucleo.acceso(disp))

            def trabajo(web=web, canal=canal, dia=self.dia, resultado=resultado):
                try:
                    resultado.append(buscar_dia(web, canal, dia))
                except Exception as e:
                    resultado.append(motor.clasificar(e))

            threading.Thread(target=trabajo, daemon=True).start()
            v.pantalla.mensaje("Buscando grabaciones…")
        if self.b_mov.isChecked():
            self._buscar_movimiento(vistas)
        self._unir()

    # -- movimiento
    def _efectivos(self, v: Vista) -> list[Tramo]:
        """Lo que se reproduce de esa cámara: todo lo grabado o solo el movimiento."""
        if not self.b_mov.isChecked():
            return v.tramos
        return recortar(v.movimiento, v.tramos) if v.movimiento else []

    def _alternar_movimiento(self, _activo: bool) -> None:
        hora, seguir = self._hora_actual(), self.reproduciendo
        self._parar()
        self.posicion = hora
        self._seguir = self._seguir or seguir
        if self.b_mov.isChecked():
            self._buscar_movimiento([v for v in self.vistas if v.movimiento is None and v.busca_mov is None])
        self._unir()
        self._mensajes()
        self._reanudar()

    def _buscar_movimiento(self, vistas: list[Vista]) -> None:
        for v in vistas:
            v.busca_mov = resultado = []
            disp, canal = self.nucleo.config.camara(v.clave)
            web = Web(disp, self.nucleo.config.clave(disp.id), self.nucleo.acceso(disp))

            def trabajo(web=web, canal=canal, dia=self.dia, resultado=resultado):
                r = self._registro(web, dia)
                resultado.append(r if isinstance(r, motor.Fallo) else r.get(canal, []))

            threading.Thread(target=trabajo, daemon=True).start()
        if vistas:
            self._avisar("Leyendo el registro de movimiento del NVR…")

    def _registro(self, web: Web, dia: date):
        """En un hilo de búsqueda. Las cámaras de un mismo equipo comparten la consulta."""
        with self._cerrojo_registros:
            k = (web.disp.id, dia)
            if k not in self._registros:
                try:
                    self._registros[k] = movimiento_dia(web, list(range(1, web.disp.canales + 1)), dia)
                except Exception as e:
                    self._registros[k] = motor.clasificar(e)
            return self._registros[k]

    def _mensajes(self) -> None:
        """Lo que dice cada recuadro en pausa."""
        for v in self.vistas:
            if v.busqueda is not None or v.rep or not v.tramos:
                continue
            if self.b_mov.isChecked() and v.busca_mov is not None:
                v.pantalla.mensaje("Buscando movimiento…")
            elif self.b_mov.isChecked() and not self._efectivos(v):
                v.pantalla.mensaje("Sin movimiento registrado en este día")
            else:
                v.pantalla.mensaje("En pausa" if self.posicion else "Elige una hora en la línea de tiempo")

    def _reanudar(self) -> None:
        if self._seguir and self._busqueda is None:
            self._seguir = False
            if self.posicion and tramo_desde(self.todos, self.posicion):
                self.ir_a(self.posicion)

    def _recoger_busquedas(self) -> None:
        for v in self.vistas:
            if not v.busqueda:
                continue
            r, v.busqueda = v.busqueda[0], None
            if isinstance(r, motor.Fallo):
                v.pantalla.mensaje(str(r), True)
            elif not r:
                v.pantalla.mensaje("No hay grabaciones de esta cámara en ese día")
            else:
                v.tramos = r
            self._unir()
            self._mensajes()
        for v in self.vistas:
            if not v.busca_mov:
                continue
            r, v.busca_mov = v.busca_mov[0], None
            if isinstance(r, motor.Fallo):
                v.movimiento = []
                nombre = self.nucleo.config.nombre_camara(v.clave)
                self._avisar(f"{nombre}: no se pudo leer el movimiento ({r})")
            else:
                v.movimiento = r
            self._unir()
            self._mensajes()
        self._reanudar()

    def _unir(self) -> None:
        base = self._medianoche()
        self.todos = unir([t for v in self.vistas for t in self._efectivos(v)], base, base + timedelta(days=1))
        self._mostrar_tramos()
        self._botones()

    def _mostrar_tramos(self) -> None:
        base = self._medianoche()

        def segundos(tramos):
            return [((t.inicio - base).total_seconds(), (t.fin - base).total_seconds()) for t in tramos]

        mov = self.b_mov.isChecked()
        self.linea.poner_tramos([segundos(v.tramos) for v in self.vistas],
                                self.vistas.index(self.sel) if self.sel in self.vistas else 0,
                                [segundos(self._efectivos(v)) if mov else [] for v in self.vistas])

    # -- reproducción
    def _parar(self) -> None:
        self._salto.stop()
        if self.sincro:
            self.posicion = self.sincro.ahora() or self.sincro.momento
            self.sincro = None
        for v in self.vistas:
            if v.rep:
                v.rep.detener()
                v.rep = None

    def ir_a(self, momento: datetime) -> None:
        if not self.todos:
            return
        self._parar()
        base = self._medianoche()
        momento = min(max(momento, base), base + timedelta(seconds=DIA - 1))
        tramo = tramo_desde(self.todos, momento)
        if tramo is None:
            self._avisar("No hay movimiento después de esa hora" if self.b_mov.isChecked()
                         else "No hay nada grabado después de esa hora")
            # Cerca del final del último tramo, para no dejar la ventana sin nada que ver.
            momento = max(self.todos[-1].inicio, self.todos[-1].fin - timedelta(seconds=30))
        elif momento < tramo.inicio:
            que = "movimiento" if self.b_mov.isChecked() else "grabación"
            self._avisar(f"A esa hora no hay {que}: se salta a las {tramo.inicio:%H:%M:%S}")
            momento = tramo.inicio
        self.posicion = momento
        for v in self.vistas:
            if self._efectivos(v):
                v.pantalla.mensaje("Cargando…")
        self._salto.start()
        self._botones()

    def _abrir(self) -> None:
        con_video = [(v, t) for v in self.vistas if (t := self._efectivos(v))]
        self.sincro = Sincronia(self.posicion, len(con_video), self.velocidad.currentData())
        for v, tramos in con_video:
            v.rep = self.nucleo.crear_reproductor(v.clave, tramos, self.posicion, self.sincro)
        self._botones()

    def alternar(self) -> None:
        if self.reproduciendo:
            self._parar()
            self._mensajes()
            self._botones()
        elif self.todos:
            self.ir_a(self.posicion or self.todos[0].inicio)

    def _cambiar_velocidad(self, _i: int) -> None:
        if self.reproduciendo:  # cada velocidad se pide al NVR al conectar
            self.ir_a(self._hora_actual())

    def _paso_velocidad(self, paso: int) -> None:
        i = self.velocidad.currentIndex() + paso
        if 0 <= i < self.velocidad.count():
            self.velocidad.setCurrentIndex(i)

    def saltar(self, segundos: int) -> None:
        actual = self._hora_actual()
        if actual:
            self.ir_a(actual + timedelta(seconds=segundos))

    def _hora_actual(self) -> datetime | None:
        return (self.sincro.ahora() if self.sincro else None) or self.posicion

    def _ir_a_hora(self) -> None:
        self.ir_a(datetime.combine(self.dia, self.ir.time().toPython()))

    def _capturar(self) -> None:
        if self.rep:
            self.nucleo.capturar(self.clave, self.rep, self.rep.posicion)

    # -- exportación
    def marcar(self, cual: str) -> None:
        actual = self._hora_actual()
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
            self._avisar("La cámara seleccionada no grabó nada entre esas dos horas")
            return
        self.nucleo.exportar(self.clave, self.tramos, self.inicio, self.fin)
        nombre = self.nucleo.config.nombre_camara(self.clave)
        self._avisar(f"Exportando {nombre} al ritmo del NVR: puede tardar lo que dura el fragmento")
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
        hay = bool(self.todos)
        con_hora = hay and self.posicion is not None
        self.b_play.setText("Pausar" if self.reproduciendo else "Reproducir")
        self.b_play.setEnabled(hay)
        for b in (*self.b_saltos, self.b_inicio, self.b_fin):
            b.setEnabled(con_hora)
        self.b_ir.setEnabled(hay)
        self.b_captura.setEnabled(self.sel is not None and self.rep is not None)
        self.b_agregar.setEnabled(len(self.vistas) < MAX_VISTAS)
        self.b_retirar.setEnabled(len(self.vistas) > 1)
        self.b_quitar.setEnabled(bool(self.inicio or self.fin))
        exportando = self.nucleo.exportador is not None
        self.b_exportar.setText("Cancelar exportación" if exportando else "Exportar")
        self.b_exportar.setEnabled(exportando or bool(self.sel and self.tramos and self.inicio and self.fin))

    def _tick(self) -> None:
        if self._busqueda:
            self._recoger_busquedas()
        e = self.nucleo.exportador
        if self.progreso.isHidden() == (e is not None):  # pudo empezar en otra ventana
            self.progreso.setVisible(e is not None)
            self._botones()
        if e:
            self.progreso.setValue(round(e.avance * 1000))
        if self.sincro:
            self._seguir_reproduccion()
        if self.posicion:
            s = (self.posicion - self._medianoche()).total_seconds()
            self.hora.setText(hhmmss(s))
            self.linea.poner_cursor(min(s, DIA))
        else:
            self.hora.setText("--:--:--")
            self.linea.poner_cursor(None)

    def _seguir_reproduccion(self) -> None:
        s = self.sincro
        s.revisar()
        dpr = self.devicePixelRatioF()
        activos = 0
        for v in self.vistas:
            r = v.rep
            if not r:
                continue
            p = v.pantalla
            r.objetivo = (round(p.width() * dpr), round(p.height() * dpr))
            datos = r.tomar_imagen()
            if datos is not None:
                alto, ancho, _ = datos.shape
                p.imagen = QImage(datos.data, ancho, alto, datos.strides[0], QImage.Format.Format_RGB32)
                p.proporcion = r.proporcion
                p.update()
            if r.estado == motor.EN_VIVO:
                p.mensaje("" if s.en_marcha or len(self.vistas) == 1 else "Sincronizando…")
            elif r.estado == motor.REINTENTANDO:
                p.mensaje(f"{r.detalle}\nReintentando…")
            elif r.estado == ESPERANDO:
                que = "movimiento" if self.b_mov.isChecked() else "grabación"
                p.mensaje(f"Sin {que} a esta hora\nEl siguiente tramo empieza a las {r.espera_hasta:%H:%M:%S}"
                          if r.espera_hasta else f"Sin {que} a esta hora")
            elif r.estado in (motor.RECHAZADO, motor.DETENIDO, TERMINADO):
                v.rep = None
                fin = r.estado == TERMINADO
                p.mensaje("Fin de las grabaciones de esta cámara en este día" if fin else r.detalle, not fin)
                self._botones()
                continue
            activos += 1
        if not activos:
            self._parar()
            self._botones()
            return
        self.posicion = s.ahora() or s.momento
        # Si ninguna cámara grabó a esta hora, se salta hasta la próxima grabación.
        reps = [v.rep for v in self.vistas if v.rep]
        if s.en_marcha and all(r.estado == ESPERANDO and r.espera_hasta for r in reps):
            proxima = min(r.espera_hasta for r in reps)
            if proxima - self.posicion > s.adelanto:
                s.saltar(proxima - s.adelanto)

    def closeEvent(self, e) -> None:
        self._reloj.stop()
        self._parar()
        super().closeEvent(e)
