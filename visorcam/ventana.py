"""Ventana principal, ventanas de mosaico adicionales y lista de dispositivos."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QPoint, QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDockWidget, QFileDialog, QHBoxLayout, QInputDialog, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QPushButton, QToolBar, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import __version__
from .dialogos import DialogoCuadricula, DialogoDispositivo
from .modelo import PREDEFINIDAS, disposicion
from .mosaico import Mosaico, mime_camaras
from .nucleo import Nucleo
from .reproduccion import VentanaGrabaciones

REPOSITORIO = "https://github.com/jofuentes/visorcam"
ACERCA_DE = (
    "<h3>VisorCam {version}</h3>"
    "<p>Visor de cámaras Hikvision y Dahua y de sus grabaciones.</p>"
    "<p>Software libre bajo la licencia GNU GPL, versión 3 o posterior. Se ofrece SIN NINGUNA "
    "GARANTÍA. Puedes redistribuirlo y modificarlo según sus términos.</p>"
    f"<p>Código fuente y licencia: <a href='{REPOSITORIO}'>{REPOSITORIO}</a></p>"
    "<p>Usa Qt for Python {pyside} (LGPLv3), PyAV {pyav} con FFmpeg {ffmpeg} (LGPLv3; incluye "
    "x264 y x265, GPLv2+), NumPy (BSD) y keyring (MIT). Detalle en "
    f"<a href='{REPOSITORIO}/blob/main/AVISOS-TERCEROS.md'>AVISOS-TERCEROS.md</a>.</p>"
)

ESTILO = """
QWidget { background: #1b1f23; color: #dfe4e8; }
QMainWindow::separator { background: #0c0e10; width: 4px; }
QToolBar { border: 0; padding: 4px; spacing: 2px; }
QToolButton, QPushButton { border: 1px solid transparent; border-radius: 4px; padding: 5px 9px; }
QPushButton { background: #2a3036; }
QToolButton:hover, QPushButton:hover { background: #343b42; }
QToolButton:checked { background: #343b42; border-color: #e8a33d; }
QToolButton:focus, QPushButton:focus { border-color: #e8a33d; }
QToolButton:disabled, QPushButton:disabled { color: #66707a; }
QToolButton::menu-indicator { image: none; }
QToolButton#qt_toolbar_ext_button { padding: 0; border: 0; background: #343b42; }
QLineEdit, QAbstractSpinBox, QComboBox { background: #101316; border: 1px solid #3a424a;
    border-radius: 4px; padding: 5px; selection-background-color: #8a5f1e; }
QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus { border-color: #e8a33d; }
QTreeWidget { background: #15181b; border: 0; outline: 0; }
QTreeWidget::item { padding: 4px 2px; }
QTreeWidget::item:hover { background: #242a2f; }
QTreeWidget::item:selected { background: #4a3818; color: #ffffff; }
QMenu { border: 1px solid #3a424a; padding: 4px; }
QMenu::item { padding: 5px 24px; }
QMenu::item:selected { background: #343b42; }
QMenu::item:disabled { color: #66707a; }
QMenu::separator { height: 1px; background: #3a424a; margin: 4px 6px; }
QStatusBar { color: #9aa4ad; }
"""


def icono_disposicion(nombre: str, lado: int = 20, escala: int = 2) -> QIcon:
    filas, cols, rects = disposicion(nombre)
    pix = QPixmap(lado * escala, lado * escala)
    pix.setDevicePixelRatio(escala)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    for f, c, alto, ancho in rects:
        caja = QRectF(lado * c / cols, lado * f / filas, lado * ancho / cols, lado * alto / filas)
        p.fillRect(caja.adjusted(0.5, 0.5, -0.5, -0.5), QColor("#b8c1c9"))
    p.end()
    return QIcon(pix)


def icono_mas() -> QIcon:
    pix = QPixmap(32, 32)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setPen(QPen(QColor("#e8a33d"), 4))
    for x in (6, 16):
        p.drawPolyline([QPoint(x, 6), QPoint(x + 9, 16), QPoint(x, 26)])
    p.end()
    return QIcon(pix)


class VentanaMosaico(QMainWindow):
    """Un mosaico con su barra. Se puede abrir una por monitor."""

    def __init__(self, nucleo: Nucleo):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.nucleo = nucleo
        self.setWindowTitle("VisorCam · Mosaico")
        self.mosaico = Mosaico(nucleo, self)
        self.setCentralWidget(self.mosaico)
        self._ocultos: list[QWidget] = []
        self._estaba_maximizada = False
        self._crear_barra()
        self.statusBar().showMessage("Doble clic en una cámara para ampliarla")
        nucleo.aviso.connect(self._avisar)
        nucleo.vistas_cambiadas.connect(self._llenar_vistas)
        nucleo.grabaciones_cambiadas.connect(self._actualizar)
        self.mosaico.cambiado.connect(self._actualizar)
        self._actualizar()
        self.resize(960, 600)

    def _avisar(self, texto: str) -> None:
        self.statusBar().showMessage(texto, 10000)

    # -- barra
    def _crear_barra(self) -> None:
        barra = self.barra = QToolBar("Mosaico", movable=False)
        barra.setIconSize(QSize(20, 20))
        barra.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.addToolBar(barra)
        self.botones: dict[str, QAction] = {}
        for nombre in PREDEFINIDAS:
            a = barra.addAction(icono_disposicion(nombre), nombre)
            a.setToolTip(f"Mosaico {nombre}".replace("x", "×"))
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, n=nombre: self.mosaico.poner_disposicion(n))
            self.botones[nombre] = a
        self.personalizada = barra.addAction("Personalizar", self._personalizada)
        self.personalizada.setToolTip("Elegir filas y columnas")
        self.personalizada.setCheckable(True)
        barra.addSeparator()
        self.menu_vistas = QMenu(self)
        self._menu_boton("Vistas", self.menu_vistas, "Guardar y abrir mosaicos")
        barra.addSeparator()
        self.accion_capturar = barra.addAction("Capturar", self._capturar)
        self.accion_grabar = barra.addAction("Grabar", self._grabar)
        self.accion_grabaciones = barra.addAction("Grabaciones", self._grabaciones)
        self.accion_grabaciones.setToolTip("Ver lo grabado en el NVR por la cámara seleccionada")
        barra.addSeparator()
        pantalla = barra.addAction("Pantalla completa", self.alternar_pantalla)
        pantalla.setToolTip("F11 · Esc para salir")
        self._extras_barra()
        # El icono propio del botón de desbordamiento es negro: no se ve en tema oscuro.
        mas = barra.findChild(QToolButton, "qt_toolbar_ext_button")
        if mas:
            mas.setIcon(icono_mas())
        for tecla, f in (("F11", self.alternar_pantalla), ("Esc", self._escape),
                         ("Ctrl+P", self._capturar), ("Ctrl+R", self._grabar)):
            a = QAction(self, shortcut=QKeySequence(tecla))
            a.triggered.connect(f)
            self.addAction(a)
        # Suprimir solo actúa con el mosaico enfocado, no al escribir en el filtro.
        quitar = QAction(self.mosaico, shortcut=QKeySequence("Del"))
        quitar.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        quitar.triggered.connect(self.mosaico.quitar_seleccionada)
        self.mosaico.addAction(quitar)
        self.mosaico.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._llenar_vistas()

    def _menu_boton(self, texto: str, menu: QMenu, ayuda: str) -> None:
        b = QToolButton(text=texto + " ▾", toolTip=ayuda)
        b.setMenu(menu)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.barra.addWidget(b)

    def _extras_barra(self) -> None:
        pass

    def _actualizar(self) -> None:
        for nombre, a in self.botones.items():
            a.setChecked(nombre == self.mosaico.nombre)
        self.personalizada.setChecked(self.mosaico.nombre not in self.botones)
        sel = self.mosaico.seleccionada
        clave = sel.clave if sel else None
        self.accion_capturar.setEnabled(bool(clave))
        self.accion_grabar.setEnabled(bool(clave))
        self.accion_grabaciones.setEnabled(self.nucleo.tiene_grabaciones(clave))
        self.accion_grabar.setText("Detener grabación" if clave in self.nucleo.grabadores else "Grabar")

    def _personalizada(self) -> None:
        filas, cols, _ = disposicion(self.mosaico.nombre)
        d = DialogoCuadricula(self, filas, cols)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.mosaico.poner_disposicion(d.nombre())
        self._actualizar()

    def _capturar(self) -> None:
        if self.mosaico.seleccionada:
            self.mosaico.seleccionada.capturar()

    def _grabar(self) -> None:
        sel = self.mosaico.seleccionada
        if sel and sel.clave:
            self.nucleo.alternar_grabacion(sel.clave)

    def _grabaciones(self) -> None:
        sel = self.mosaico.seleccionada
        if sel and self.nucleo.tiene_grabaciones(sel.clave):
            self.nucleo.ver_grabaciones.emit(sel.clave)

    # -- vistas
    def _llenar_vistas(self) -> None:
        m, vistas = self.menu_vistas, self.nucleo.config.vistas
        m.clear()
        for nombre in sorted(vistas, key=str.casefold):
            m.addAction(nombre.replace("&", "&&"), lambda n=nombre: self._abrir_vista(n))
        if not vistas:
            m.addAction("No hay vistas guardadas").setEnabled(False)
        m.addSeparator()
        m.addAction("Guardar mosaico actual…", self._guardar_vista)
        borrar = m.addMenu("Eliminar vista")
        borrar.setEnabled(bool(vistas))
        for nombre in sorted(vistas, key=str.casefold):
            borrar.addAction(nombre.replace("&", "&&"), lambda n=nombre: self._borrar_vista(n))
        m.addSeparator()
        m.addAction("Vaciar mosaico", self.mosaico.vaciar)

    def _abrir_vista(self, nombre: str) -> None:
        self.mosaico.cargar(self.nucleo.config.vistas[nombre])
        self._avisar(f"Vista «{nombre}»")

    def _guardar_vista(self) -> None:
        nombre, ok = QInputDialog.getText(self, "Guardar vista", "Nombre de la vista:")
        nombre = nombre.strip()
        if not ok or not nombre:
            return
        if nombre in self.nucleo.config.vistas and not preguntar(
            self, "Guardar vista", f"Ya existe la vista «{nombre}».", "Reemplazar"
        ):
            return
        self.nucleo.config.vistas[nombre] = self.mosaico.exportar()
        self.nucleo.guardar()
        self.nucleo.vistas_cambiadas.emit()
        self._avisar(f"Vista «{nombre}» guardada")

    def _borrar_vista(self, nombre: str) -> None:
        if preguntar(self, "Eliminar vista", f"¿Eliminar la vista «{nombre}»?", "Eliminar"):
            self.nucleo.config.vistas.pop(nombre, None)
            self.nucleo.guardar()
            self.nucleo.vistas_cambiadas.emit()

    # -- pantalla completa
    def _accesorios(self) -> list[QWidget]:
        return [self.barra, self.statusBar()]

    def alternar_pantalla(self) -> None:
        if self.isFullScreen():
            for w in self._ocultos:
                w.show()
            self._ocultos = []
            self.showMaximized() if self._estaba_maximizada else self.showNormal()
        else:
            self._estaba_maximizada = self.isMaximized()
            self._ocultos = [w for w in self._accesorios() if not w.isHidden()]
            for w in self._ocultos:
                w.hide()
            self.showFullScreen()

    def _escape(self) -> None:
        if self.mosaico.maximizada:
            self.mosaico.alternar_maximizada(self.mosaico.maximizada)
        elif self.isFullScreen():
            self.alternar_pantalla()

    def closeEvent(self, e) -> None:
        self.mosaico.detener()
        super().closeEvent(e)


class ArbolCamaras(QTreeWidget):
    """Lista de dispositivos; cada elemento guarda las cámaras que representa."""

    CLAVES = Qt.ItemDataRole.UserRole
    DISP = Qt.ItemDataRole.UserRole + 1

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setExpandsOnDoubleClick(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def mimeData(self, items):
        claves = [k for it in items for k in it.data(0, self.CLAVES)]
        return mime_camaras(list(dict.fromkeys(claves)))


class VentanaPrincipal(VentanaMosaico):
    def __init__(self, nucleo: Nucleo):
        self.extras: list[QMainWindow] = []
        super().__init__(nucleo)
        self.setWindowTitle("VisorCam")
        self._crear_lista()
        nucleo.dispositivos_cambiados.connect(self._llenar_arbol)
        nucleo.ver_grabaciones.connect(self._ver_grabaciones)
        self._llenar_arbol()
        self.resize(1200, 720)
        ultima = nucleo.config.ultima
        if ultima.get("geometria"):
            self.restoreGeometry(QByteArray.fromHex(ultima["geometria"].encode()))
        if ultima.get("celdas"):
            self.mosaico.cargar(ultima)
        self.mosaico.setFocus()

    def _extras_barra(self) -> None:
        self.barra.addAction("Nueva ventana", self._nueva_ventana).setToolTip(
            "Otro mosaico, por ejemplo para un segundo monitor")
        menu = QMenu(self)
        for clave, texto in (("estirar", "Estirar la imagen a la celda"),
                             ("info", "Mostrar resolución y fps"),
                             ("gpu", "Decodificar en la GPU al ampliar")):
            a = menu.addAction(texto)
            a.setCheckable(True)
            a.setChecked(self.nucleo.config.ajustes[clave])
            a.toggled.connect(lambda v, k=clave: self.nucleo.ajuste(k, v))
        menu.addSeparator()
        menu.addAction("Abrir carpeta de capturas y grabaciones", self._abrir_carpeta)
        menu.addAction("Cambiar carpeta…", self._cambiar_carpeta)
        menu.addSeparator()
        menu.addAction("Acerca de VisorCam", self._acerca_de)
        self._menu_boton("Opciones", menu, "Ajustes del visor")

    def _acerca_de(self) -> None:
        from PySide6 import __version__ as pyside
        import av

        QMessageBox.about(self, "Acerca de VisorCam", ACERCA_DE.format(
            version=__version__, pyside=pyside, pyav=av.__version__, ffmpeg=av.ffmpeg_version_info))

    def _accesorios(self) -> list[QWidget]:
        return [*super()._accesorios(), self.panel]

    def _nueva_ventana(self) -> None:
        self._abrir_extra(VentanaMosaico(self.nucleo))

    def _ver_grabaciones(self, clave: str) -> None:
        self._abrir_extra(VentanaGrabaciones(self.nucleo, clave))

    def _abrir_extra(self, v: QMainWindow) -> None:
        self.extras.append(v)
        v.destroyed.connect(lambda: self.extras.remove(v) if v in self.extras else None)
        v.show()

    def _abrir_carpeta(self) -> None:
        carpeta = Path(self.nucleo.config.ajustes["carpeta"])
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
        except OSError:
            self._avisar(f"No se puede crear la carpeta {carpeta}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(carpeta)))

    def _cambiar_carpeta(self) -> None:
        nueva = QFileDialog.getExistingDirectory(
            self, "Carpeta de capturas y grabaciones", self.nucleo.config.ajustes["carpeta"])
        if nueva:
            self.nucleo.ajuste("carpeta", nueva)

    # -- lista de dispositivos
    def _crear_lista(self) -> None:
        self.filtro = QLineEdit(placeholderText="Buscar cámara", clearButtonEnabled=True)
        self.filtro.textChanged.connect(self._filtrar)
        self.arbol = ArbolCamaras()
        self.arbol.itemDoubleClicked.connect(self._doble_clic)
        self.arbol.customContextMenuRequested.connect(self._menu_arbol)
        self.arbol.itemSelectionChanged.connect(self._botones_lista)
        anadir = QPushButton("Añadir")
        anadir.clicked.connect(lambda: self._editar(None))
        self.b_editar = QPushButton("Editar")
        self.b_editar.clicked.connect(lambda: self._editar(self._disp_actual()))
        self.b_eliminar = QPushButton("Eliminar")
        self.b_eliminar.clicked.connect(lambda: self._eliminar(self._disp_actual()))
        fila = QHBoxLayout()
        for b in (anadir, self.b_editar, self.b_eliminar):
            fila.addWidget(b)
        contenido = QWidget()
        caja = QVBoxLayout(contenido)
        caja.setContentsMargins(6, 6, 6, 6)
        caja.addWidget(self.filtro)
        caja.addWidget(self.arbol)
        caja.addLayout(fila)
        self.panel = QDockWidget("Cámaras", self)
        self.panel.setObjectName("camaras")
        self.panel.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.panel.setWidget(contenido)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.panel)
        self.resizeDocks([self.panel], [250], Qt.Orientation.Horizontal)
        ver = self.panel.toggleViewAction()
        self.barra.insertAction(self.barra.actions()[0], ver)

    def _llenar_arbol(self) -> None:
        a, n = self.arbol, self.nucleo
        cerrados = {a.topLevelItem(i).data(0, a.DISP) for i in range(a.topLevelItemCount())
                    if not a.topLevelItem(i).isExpanded()}
        a.clear()
        for d in sorted(n.config.dispositivos.values(), key=lambda d: d.nombre.casefold()):
            claves = n.camaras(d.id)
            raiz = QTreeWidgetItem([d.nombre if d.canales > 1 else d.nombre_canal(1)])
            raiz.setData(0, a.CLAVES, claves)
            raiz.setData(0, a.DISP, d.id)
            raiz.setToolTip(0, d.host)
            a.addTopLevelItem(raiz)
            if d.canales > 1:
                for c, clave in enumerate(claves, 1):
                    it = QTreeWidgetItem([d.nombres.get(str(c)) or f"Canal {c}"])
                    it.setData(0, a.CLAVES, [clave])
                    it.setData(0, a.DISP, d.id)
                    raiz.addChild(it)
                raiz.setExpanded(d.id not in cerrados)
        self._filtrar()
        self._botones_lista()

    def _filtrar(self) -> None:
        texto = self.filtro.text().strip().casefold()
        for i in range(self.arbol.topLevelItemCount()):
            raiz = self.arbol.topLevelItem(i)
            propia = texto in raiz.text(0).casefold() or texto in raiz.toolTip(0)
            alguna = False
            for j in range(raiz.childCount()):
                ve = propia or texto in raiz.child(j).text(0).casefold()
                raiz.child(j).setHidden(not ve)
                alguna |= ve
            raiz.setHidden(not (propia or alguna))

    def _disp_actual(self) -> str | None:
        it = self.arbol.currentItem()
        return it.data(0, self.arbol.DISP) if it else None

    def _botones_lista(self) -> None:
        hay = bool(self.arbol.selectedItems())
        self.b_editar.setEnabled(hay)
        self.b_eliminar.setEnabled(hay)

    def _doble_clic(self, it: QTreeWidgetItem) -> None:
        claves = it.data(0, self.arbol.CLAVES)
        if len(claves) == 1:
            self.mosaico.colocar(claves[0])
        else:
            self.mosaico.mostrar_todas(claves)

    def _menu_arbol(self, pos) -> None:
        it = self.arbol.itemAt(pos)
        if not it:
            return
        disp_id, claves = it.data(0, self.arbol.DISP), it.data(0, self.arbol.CLAVES)
        menu = QMenu(self)
        menu.addAction("Ver" if len(claves) == 1 else "Ver todos los canales",
                       lambda: self._doble_clic(it))
        if len(claves) == 1:
            if self.nucleo.tiene_grabaciones(claves[0]):
                menu.addAction("Ver grabaciones…", lambda: self._ver_grabaciones(claves[0]))
            menu.addAction("Cambiar nombre…", lambda: self._renombrar(claves[0]))
        menu.addSeparator()
        menu.addAction("Reconectar", lambda: self.nucleo.reconectar(disp_id))
        menu.addAction("Editar dispositivo…", lambda: self._editar(disp_id))
        menu.addAction("Eliminar dispositivo…", lambda: self._eliminar(disp_id))
        menu.exec(self.arbol.viewport().mapToGlobal(pos))

    def _renombrar(self, clave: str) -> None:
        disp, canal = self.nucleo.config.camara(clave)
        nombre, ok = QInputDialog.getText(
            self, "Cambiar nombre", "Nombre de la cámara (vacío: el original):",
            text=disp.nombre_canal(canal))
        if ok:
            if nombre.strip():
                disp.nombres[str(canal)] = nombre.strip()
            else:
                disp.nombres.pop(str(canal), None)
            self.nucleo.guardar()
            self.nucleo.dispositivos_cambiados.emit()

    def _editar(self, disp_id: str | None) -> None:
        cfg = self.nucleo.config
        disp = cfg.dispositivos.get(disp_id) if disp_id else None
        d = DialogoDispositivo(self, disp, cfg.clave(disp.id) if disp else "")
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        if disp and disp.canales == d.resultado.canales == 1 and disp.nombre != d.resultado.nombre:
            d.resultado.nombres.pop("1", None)
        if not self.nucleo.guardar_dispositivo(d.resultado, d.clave):
            QMessageBox.warning(
                self, "Contraseña sin cifrar",
                "Este equipo no tiene un almacén de contraseñas disponible. La contraseña se "
                f"guardó sin cifrar en:\n{cfg.ruta}")

    def _eliminar(self, disp_id: str | None) -> None:
        disp = self.nucleo.config.dispositivos.get(disp_id) if disp_id else None
        if disp and preguntar(
            self, "Eliminar dispositivo",
            f"¿Eliminar «{disp.nombre}»? También se quitará de las vistas guardadas.", "Eliminar",
        ):
            self.nucleo.eliminar_dispositivo(disp.id)

    # -- cierre
    def closeEvent(self, e) -> None:
        n = len(self.nucleo.grabadores)
        avisos = [f"Grabaciones en curso: {n}. Se guardarán y se detendrán."] if n else []
        if self.nucleo.exportador:
            avisos.append("Hay un fragmento exportándose: se cancelará.")
        if avisos and not preguntar(self, "Salir", "\n".join(avisos), "Salir"):
            e.ignore()
            return
        self.nucleo.config.ultima = {
            **self.mosaico.exportar(),
            "geometria": bytes(self.saveGeometry().toHex()).decode(),
        }
        self.nucleo.guardar()
        for v in list(self.extras):
            v.close()
        super().closeEvent(e)
        self.nucleo.cerrar()


def preguntar(parent: QWidget, titulo: str, texto: str, aceptar: str) -> bool:
    caja = QMessageBox(QMessageBox.Icon.Question, titulo, texto, parent=parent)
    si = caja.addButton(aceptar, QMessageBox.ButtonRole.AcceptRole)
    no = caja.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
    caja.setDefaultButton(no)
    caja.exec()
    return caja.clickedButton() is si
