"""Diálogos: alta de dispositivos y cuadrícula personalizada."""

from __future__ import annotations

import threading
from copy import deepcopy
from urllib.parse import unquote, urlsplit, urlunsplit

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from . import motor
from .modelo import MARCAS, MAX_LADO, Dispositivo


def separar_credenciales(url: str) -> tuple[str, str, str]:
    """rtsp://u:c@host/x -> (rtsp://host/x, u, c)."""
    p = urlsplit(url.strip())
    cred, _, host = p.netloc.rpartition("@")
    usuario, _, clave = cred.partition(":")
    return urlunsplit((p.scheme, host, p.path, p.query, "")), unquote(usuario), unquote(clave)


def _botones(dialogo: QDialog, aceptar: str) -> QDialogButtonBox:
    caja = QDialogButtonBox()
    b = caja.addButton(aceptar, QDialogButtonBox.ButtonRole.AcceptRole)
    b.setDefault(True)
    caja.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
    caja.accepted.connect(dialogo.accept)
    caja.rejected.connect(dialogo.reject)
    return caja


def _numero(**kw) -> QSpinBox:
    return QSpinBox(buttonSymbols=QSpinBox.ButtonSymbols.NoButtons, **kw)


class DialogoDispositivo(QDialog):
    def __init__(self, parent: QWidget, disp: Dispositivo | None = None, clave_actual: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Editar dispositivo" if disp else "Añadir dispositivo")
        self.setMinimumWidth(440)
        self._original = disp
        self._clave_actual = clave_actual
        self.resultado: Dispositivo | None = None
        self.clave: str | None = None  # None: sin cambios
        self._prueba: list | None = None
        d = disp or Dispositivo("")

        self.marca = QComboBox()
        for k, v in MARCAS.items():
            self.marca.addItem(v, k)
        self.marca.setCurrentIndex(list(MARCAS).index(d.marca))
        self.nombre = QLineEdit(d.nombre, placeholderText="Ej.: NVR Almacén")
        self.host = QLineEdit(d.host, placeholderText="192.168.1.64")
        self.puerto = _numero(minimum=1, maximum=65535, value=d.puerto)
        self.puerto_web = _numero(minimum=1, maximum=65535, value=d.puerto_web)
        self.puerto_web.setToolTip("Para buscar grabaciones. Con 443 u 8443 se usa HTTPS")
        self.usuario = QLineEdit(d.usuario)
        self.campo_clave = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        if disp and clave_actual:
            self.campo_clave.setPlaceholderText("Sin cambios")
        self.canales = _numero(minimum=1, maximum=256, value=d.canales)
        self.canales.setToolTip("1 para una cámara suelta; en un NVR/DVR, su número de canales")
        self.url1 = QLineEdit(d.url_principal, placeholderText="rtsp://192.168.1.70:554/stream1")
        self.url2 = QLineEdit(d.url_secundaria, placeholderText="Opcional")
        self.transporte = QComboBox()
        self.transporte.addItem("TCP (recomendado)", "tcp")
        self.transporte.addItem("UDP", "udp")
        self.transporte.setCurrentIndex(0 if d.transporte == "tcp" else 1)

        self.form = QFormLayout()
        for texto, campo in (
            ("Marca", self.marca), ("Nombre", self.nombre), ("IP o dominio", self.host),
            ("Puerto RTSP", self.puerto), ("Puerto web", self.puerto_web),
            ("URL principal", self.url1),
            ("URL secundaria", self.url2), ("Usuario", self.usuario),
            ("Contraseña", self.campo_clave), ("Canales", self.canales),
            ("Transporte", self.transporte),
        ):
            self.form.addRow(texto, campo)
        self.boton_probar = QPushButton("Probar conexión", autoDefault=False)
        self.boton_probar.clicked.connect(self._probar)
        self.mensaje = QLabel(wordWrap=True)

        caja = QVBoxLayout(self)
        caja.addLayout(self.form)
        caja.addWidget(self.boton_probar)
        caja.addWidget(self.mensaje)
        caja.addWidget(_botones(self, "Guardar"))
        self._sondeo = QTimer(self, interval=100, timeout=self._revisar_prueba)
        self.marca.currentIndexChanged.connect(self._ajustar)
        self._ajustar()

    def _ajustar(self) -> None:
        generico = self.marca.currentData() == "generico"
        for campo in (self.host, self.puerto, self.puerto_web, self.canales):
            self.form.setRowVisible(campo, not generico)
        for campo in (self.url1, self.url2):
            self.form.setRowVisible(campo, generico)

    def _avisar(self, texto: str, color: str = "#ff7b7f") -> None:
        self.mensaje.setStyleSheet(f"color: {color}")
        self.mensaje.setText(texto)

    def _leer(self) -> tuple[Dispositivo, str | None] | None:
        d = deepcopy(self._original) if self._original else Dispositivo("")
        d.marca = self.marca.currentData()
        d.usuario = self.usuario.text().strip()
        d.transporte = self.transporte.currentData()
        clave = self.campo_clave.text() or None
        if d.marca == "generico":
            url1, u, c = separar_credenciales(self.url1.text())
            partes = urlsplit(url1)
            if partes.scheme not in ("rtsp", "rtsps") or not partes.hostname:
                self._avisar("La URL principal debe empezar por rtsp:// e incluir el equipo")
                return None
            if u:  # credenciales pegadas en la URL: se guardan aparte
                d.usuario, clave = u, c or clave
            d.url_principal = url1
            d.url_secundaria = separar_credenciales(self.url2.text())[0]
            if d.url_secundaria and urlsplit(d.url_secundaria).scheme not in ("rtsp", "rtsps"):
                self._avisar("La URL secundaria debe empezar por rtsp://")
                return None
            d.canales = 1
            d.host = partes.hostname
        else:
            host = self.host.text().strip()
            if "//" in host:
                host = urlsplit(host).hostname or ""
            host = host.strip("[]/ ")
            if not host or any(c in host for c in " /@?#"):
                self._avisar("Escribe la IP o el dominio del dispositivo")
                return None
            if not d.usuario:
                self._avisar("Escribe el usuario del dispositivo")
                return None
            d.puerto_web = self.puerto_web.value()
            d.host, d.puerto, d.canales = host, self.puerto.value(), self.canales.value()
        d.nombre = self.nombre.text().strip() or d.host
        return d, clave

    def _probar(self) -> None:
        leido = self._leer()
        if not leido:
            return
        d, clave = leido
        url = d.url(1, True, self._clave_actual if clave is None else clave)
        self._prueba = resultado = []
        threading.Thread(
            target=lambda: resultado.append(motor.probar(url, d.transporte)), daemon=True
        ).start()
        self.boton_probar.setEnabled(False)
        self._avisar("Conectando…", "#9aa4ad")
        self._sondeo.start()

    def _revisar_prueba(self) -> None:
        if self._prueba:
            correcto, texto = self._prueba[0]
            self._sondeo.stop()
            self.boton_probar.setEnabled(True)
            self._avisar(texto, "#6fcf97" if correcto else "#ff7b7f")

    def accept(self) -> None:
        leido = self._leer()
        if leido:
            self.resultado, self.clave = leido
            super().accept()


class DialogoCuadricula(QDialog):
    def __init__(self, parent: QWidget, filas: int = 2, cols: int = 3):
        super().__init__(parent)
        self.setWindowTitle("Cuadrícula personalizada")
        self.filas = _numero(minimum=1, maximum=MAX_LADO, value=filas)
        self.cols = _numero(minimum=1, maximum=MAX_LADO, value=cols)
        form = QFormLayout()
        form.addRow("Filas", self.filas)
        form.addRow("Columnas", self.cols)
        caja = QVBoxLayout(self)
        caja.addLayout(form)
        caja.addWidget(_botones(self, "Aplicar"))

    def nombre(self) -> str:
        return f"{self.filas.value()}x{self.cols.value()}"
