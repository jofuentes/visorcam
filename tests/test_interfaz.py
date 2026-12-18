import gc
import threading
import time
import weakref

import pytest
from conftest import esperar
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from visorcam.dialogos import DialogoDispositivo
from visorcam.modelo import Config, Dispositivo
from visorcam.motor import EN_VIVO, RECHAZADO
from visorcam.mosaico import mime_camaras
from visorcam.nucleo import Nucleo
from visorcam.ventana import ESTILO, VentanaPrincipal


@pytest.fixture(scope="session")
def app():
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    a.setStyleSheet(ESTILO)
    return a


@pytest.fixture
def ventana(app, tmp_path, servidor):
    s = servidor()
    cfg = Config(tmp_path / "config.json")
    cfg.ajustes["carpeta"] = str(tmp_path / "salida")
    v = VentanaPrincipal(Nucleo(cfg))
    v.srv = s
    v.d = Dispositivo("NVR", "hikvision", "127.0.0.1", s.puerto, canales=9)
    v.nucleo.guardar_dispositivo(v.d, s.clave)
    v.show()
    v.k = v.nucleo.camaras(v.d.id)
    yield v
    v.nucleo.grabadores.clear()
    v.close()


def hasta(cond, s=20):
    return esperar(cond, s, pausa)


def pausa(ms=20):
    """QTest.qWait retiene el GIL y ahogaría al servidor, que corre en este proceso."""
    fin = time.monotonic() + ms / 1000
    while time.monotonic() < fin:
        QApplication.processEvents()
        time.sleep(0.005)


def en_vivo(celdas):
    return lambda: all(c.imagen is not None and c.flujo.estado == EN_VIVO for c in celdas)


def claves(v):
    return [c.clave for c in v.mosaico.celdas]


def test_mosaico_ampliar_y_redimensionar(ventana):
    v, m = ventana, ventana.mosaico
    v._doble_clic(v.arbol.topLevelItem(0))
    assert m.nombre == "3x3" and claves(v) == v.k
    assert hasta(en_vivo(m.celdas))
    c = m.celdas[4]
    QTest.mouseDClick(c, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    assert m.maximizada is c and c.size() == m.size() and not m.celdas[0].isVisible()
    assert c.imagen is not None  # sin pantalla negra durante el cambio
    assert hasta(lambda: c.pendiente is None) and c.flujo.captura().shape == (720, 1280, 3)
    QTest.mouseDClick(c, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    assert hasta(lambda: c.pendiente is None) and c.flujo.captura().shape == (360, 640, 3)
    v.resize(700, 420)
    pausa(300)
    for x in m.celdas:
        assert m.rect().contains(x.geometry())
        assert x.imagen.width() <= x.width() * x.devicePixelRatioF() + 2


def test_reducir_y_ampliar_recupera_camaras(ventana):
    v, m = ventana, ventana.mosaico
    m.mostrar_todas(v.k)
    m.poner_disposicion("2x2")
    assert claves(v) == v.k[:4]
    m.poner_disposicion("3x3")
    assert claves(v) == v.k
    m.vaciar()
    m.celdas[8].asignar(v.k[0])
    m.poner_disposicion("1x1")
    assert claves(v) == [v.k[0]]


def test_arrastrar(ventana):
    v, m = ventana, ventana.mosaico
    mime = mime_camaras(v.k[:3])

    def soltar(celda, origen=None):
        e = QDropEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)
        if origen:
            celda.mosaico.intercambiar(origen, celda)
        else:
            celda.dropEvent(e)

    soltar(m.celdas[1])
    assert claves(v) == [None, *v.k[:3]]
    flujo = m.celdas[1].flujo
    soltar(m.celdas[0], origen=m.celdas[1])
    assert claves(v) == [v.k[0], None, *v.k[1:3]] and m.celdas[0].flujo is flujo


def test_vistas_y_restaurar(ventana):
    v, m = ventana, ventana.mosaico
    m.poner_disposicion("1+5")
    m.colocar(v.k[2])
    m.colocar(v.k[5])
    vista = m.exportar()
    flujo = m.celdas[1].flujo
    m.cargar({"disposicion": "2x2", "celdas": [v.k[5], "borrada/1"]})
    assert claves(v) == [v.k[5], None, None, None] and m.celdas[0].flujo is flujo
    m.cargar(vista)
    v.close()
    otra = VentanaPrincipal(Nucleo(Config(v.nucleo.config.ruta)))
    assert otra.mosaico.exportar() == vista
    otra.close()


def test_mala_clave_y_editar(ventana):
    v, m = ventana, ventana.mosaico
    v.nucleo.guardar_dispositivo(v.d, "mala")
    m.mostrar_todas(v.k)
    assert hasta(lambda: all(c.flujo.estado == RECHAZADO for c in m.celdas))
    assert v.srv.rechazos == 1
    v.nucleo.guardar_dispositivo(v.d, v.srv.clave)
    assert hasta(en_vivo(m.celdas))


def test_captura_grabacion_y_borrado(ventana, tmp_path):
    v, m = ventana, ventana.mosaico
    m.colocar(v.k[0])
    assert hasta(en_vivo(m.celdas[:1]))
    v._capturar()
    v._grabar()
    g = v.nucleo.grabadores[v.k[0]]
    assert hasta(lambda: g.archivos)
    m.poner_disposicion("3x3")
    pausa(1500)
    v._grabar()
    assert not v.nucleo.grabadores and hasta(lambda: not g.is_alive())
    assert len(list((tmp_path / "salida/Capturas").glob("*.jpg"))) == 1
    assert len(g.archivos) == 1 and g.archivos[0].stat().st_size > 5000
    v.nucleo.eliminar_dispositivo(v.d.id)
    assert claves(v) == [None] * 9 and v.arbol.topLevelItemCount() == 0


def test_las_ventanas_se_destruyen_en_el_hilo_de_la_interfaz(app, tmp_path):
    gc.enable()
    nucleo = Nucleo(Config(tmp_path / "c.json"))
    assert not gc.isenabled()

    class Ciclo:
        pass

    c, hilos = Ciclo(), []
    c.yo = c
    weakref.finalize(c, lambda: hilos.append(threading.current_thread()))
    del c
    assert hasta(lambda: hilos, 5) and hilos == [threading.main_thread()]
    nucleo.deleteLater()


def test_segunda_ventana(ventana):
    v = ventana
    v._nueva_ventana()
    w = v.extras[0]
    v.mosaico.colocar(v.k[0])
    w.mosaico.colocar(v.k[1])
    w.mosaico.intercambiar(v.mosaico.celdas[0], w.mosaico.celdas[0])
    assert (v.mosaico.celdas[0].clave, w.mosaico.celdas[0].clave) == (v.k[1], v.k[0])
    w.close()
    assert hasta(lambda: not v.extras)
    v.nucleo.aviso.emit("sigue viva")


def test_dialogo(app, servidor):
    s = servidor()
    d = DialogoDispositivo(None)
    d.accept()
    assert d.resultado is None and d.mensaje.text()
    d.host.setText("http://127.0.0.1/")
    d.puerto.setValue(s.puerto)
    d.campo_clave.setText(s.clave)
    d._probar()
    assert hasta(lambda: d.mensaje.text().startswith("Conexión correcta")), d.mensaje.text()
    d.accept()
    assert d.resultado.host == d.resultado.nombre == "127.0.0.1" and d.clave == s.clave
    g = DialogoDispositivo(None)
    g.marca.setCurrentIndex(2)
    g.url1.setText("rtsp://ana:a%40b@10.0.0.5/live")
    g.accept()
    assert (g.resultado.usuario, g.clave) == ("ana", "a@b")
    assert g.resultado.url_principal == "rtsp://10.0.0.5/live"


def test_acerca_de_muestra_version_y_licencia(ventana, monkeypatch):
    from visorcam import __version__
    from visorcam import ventana as modulo

    visto = []
    monkeypatch.setattr(modulo.QMessageBox, "about", lambda padre, titulo, texto: visto.append(texto))
    ventana._acerca_de()
    assert __version__ in visto[0] and "GPL" in visto[0] and "AVISOS-TERCEROS" in visto[0]
