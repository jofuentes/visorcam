import re
import time
from datetime import date, datetime, timedelta

import av
import pytest
from conftest import esperar
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from test_interfaz import app, hasta, pausa  # noqa: F401

from visorcam.grabaciones import ESPERANDO, TERMINADO, Exportador, Reproductor, Sincronia, Tramo, Web, buscar_dia, tramo_desde, unir
from visorcam.modelo import Config, Dispositivo
from visorcam.motor import EN_VIVO, RECHAZADO, Acceso, Fallo, Fuente
from visorcam.nucleo import Nucleo
from visorcam.prueba_nvr import probar_todos
from visorcam.ventana import VentanaPrincipal

DIA = date(2026, 12, 16)


def h(hora, minuto=0, seg=0, dia=16):
    return datetime(2026, 12, dia, hora, minuto, seg)


def test_url_y_tramos():
    d = Dispositivo("a", "hikvision", "10.0.0.1")
    assert d.url_grabacion(3, "p@s", h(8), h(9)) == (
        "rtsp://admin:p%40s@10.0.0.1:554/Streaming/tracks/301?starttime=20261216T080000Z&endtime=20261216T090000Z")
    d.marca = "dahua"
    assert d.url_grabacion(2, "x", h(8), h(9)).endswith(
        "/cam/playback?channel=2&subtype=0&starttime=2026_12_16_08_00_00&endtime=2026_12_16_09_00_00")
    t = unir([Tramo(h(9), h(10)), Tramo(h(22, dia=15), h(1)), Tramo(h(8), h(8, 59, 58)), Tramo(h(23), h(2, dia=17))],
             h(0), h(0, dia=17))
    assert t == [Tramo(h(0), h(1)), Tramo(h(8), h(10)), Tramo(h(23), h(0, dia=17))]
    assert tramo_desde(t, h(5)) == tramo_desde(t, h(9)) == t[1]
    assert tramo_desde(t[:2], h(10)) is None


@pytest.mark.parametrize("marca", ["hikvision", "dahua"])
def test_buscar_con_paginas(web, marca):
    # 250 archivos separados un minuto, y uno de otro canal que no debe salir.
    archivos = [(2, h(1) + timedelta(minutes=2 * i), h(1, 1) + timedelta(minutes=2 * i)) for i in range(250)]
    w = web(archivos=[*archivos, (1, h(20), h(21))])
    d = Dispositivo("n", marca, "127.0.0.1", puerto_web=w.puerto, canales=4)
    cliente = Web(d, w.clave, Acceso())
    r = buscar_dia(cliente, 2, DIA)
    assert [(t.inicio, t.fin) for t in r] == [a[1:] for a in archivos]
    assert buscar_dia(cliente, 3, DIA) == [] and not w.buscadores and w.rechazos == 0


def test_mala_clave_un_solo_intento_y_permisos(web):
    w = web()
    d = Dispositivo("n", "hikvision", "127.0.0.1", puerto_web=w.puerto)
    a = Acceso()
    for _ in range(3):
        with pytest.raises(Fallo) as e:
            buscar_dia(Web(d, "mala", a), 1, DIA)
        assert e.value.tipo == "auth"
    assert w.rechazos == 1 and a.rechazado
    w.estado = 403
    a = Acceso()
    with pytest.raises(Fallo, match="permiso"):
        buscar_dia(Web(d, w.clave, a), 1, DIA)
    assert not a.rechazado and not a.sin_grabaciones
    d.puerto_web = 1
    with pytest.raises(Fallo, match="no responde"):
        buscar_dia(Web(d, w.clave, Acceso()), 1, DIA)


def reproducir(s, tramos, momento, marca="hikvision", clave=None):
    d = Dispositivo("n", marca, "127.0.0.1", s.puerto)
    r = Reproductor(Fuente([]), Acceso(), lambda a, b: d.url_grabacion(1, clave or s.clave, a, b), tramos, momento)
    r.objetivo = (320, 180)
    r.start()
    return r


@pytest.mark.parametrize("marca", ["hikvision", "dahua"])
def test_reproduce_a_velocidad_real_y_salta_huecos(servidor, marca):
    s = servidor()
    s.prisa = 4  # el equipo envía de más: debe frenarse
    tramos = [Tramo(h(8), h(8, 0, 4)), Tramo(h(10), h(10, 0, 30))]
    r = reproducir(s, tramos, h(8, 0, 1), marca)
    assert esperar(lambda: r.estado == EN_VIVO)
    t0, p0 = time.monotonic(), r.posicion
    time.sleep(1.5)
    assert abs((r.posicion - p0).total_seconds() - (time.monotonic() - t0)) < 0.4
    assert esperar(lambda: r.posicion > h(10, 0, 1), 8) and r.estado == EN_VIVO
    assert len(s.rutas) == 2
    r.detener()
    r.join(3)
    assert not r.is_alive() and r.captura() is not None
    assert esperar(lambda: not s.conexiones)  # la sesión del NVR queda libre


def test_final_silencioso_y_mala_clave(servidor, monkeypatch):
    monkeypatch.setattr("visorcam.motor.ESPERA_LECTURA", 1.0)
    s = servidor()
    s.calla_al_final = True
    r = reproducir(s, [Tramo(h(8), h(8, 0, 3))], h(8))
    assert esperar(lambda: r.estado == TERMINADO) and r.posicion == h(8, 0, 3)
    r = reproducir(s, [Tramo(h(8), h(9))], h(8), clave="mala")
    assert esperar(lambda: r.estado == RECHAZADO) and s.rechazos == 1


def test_corte_de_red_continua_donde_iba(servidor):
    s = servidor()
    r = reproducir(s, [Tramo(h(8), h(9))], h(8, 30))
    assert esperar(lambda: r.posicion > h(8, 30, 2))
    s.cortar()
    assert esperar(lambda: len(s.rutas) == 2) and esperar(lambda: r.estado == EN_VIVO)
    assert "T08300" in s.rutas[1] and "T083000Z" not in s.rutas[1]
    r.detener()


@pytest.fixture
def visor(app, tmp_path, servidor, web):  # noqa: F811
    s = servidor()
    w = web(archivos=[(1, h(8), h(9)), (1, h(12), h(13)), (2, h(8), h(8, 30))])
    cfg = Config(tmp_path / "config.json")
    cfg.ajustes["carpeta"] = str(tmp_path / "salida")
    v = VentanaPrincipal(Nucleo(cfg))
    v.srv, v.web = s, w
    v.d = Dispositivo("NVR", "hikvision", "127.0.0.1", s.puerto, w.puerto, canales=2)
    v.nucleo.guardar_dispositivo(v.d, s.clave)
    v.show()
    yield v
    v.close()


def test_ventana(visor, tmp_path):
    v = visor
    k1, k2 = v.nucleo.camaras(v.d.id)
    v.mosaico.colocar(k1)
    assert v.accion_grabaciones.isEnabled()
    v._grabaciones()
    g = v.extras[0]
    g.fecha.setDate(DIA)
    assert hasta(lambda: g.tramos) and g.rep is None and len(g.linea.carriles[0]) == 2
    # Clic en las 8:30 de la línea de tiempo.
    QTest.mouseClick(g.linea, Qt.MouseButton.LeftButton, pos=QPoint(round(g.linea._x(8.5 * 3600)), 30))
    assert hasta(lambda: g.rep and g.rep.estado == EN_VIVO and g.pantalla.imagen is not None)
    assert abs((g.posicion - h(8, 30)).total_seconds()) < 120 and g.pantalla.texto == ""
    g._capturar()
    assert "2026-12-16_08-" in next((tmp_path / "salida/Capturas").glob("*.jpg")).name
    # Pausa: libera la sesión y conserva posición e imagen; después sigue desde ahí.
    g.alternar()
    quieta = g.posicion
    pausa(400)
    assert g.rep is None and g.posicion == quieta and g.pantalla.imagen is not None
    g.alternar()
    assert hasta(lambda: g.rep and g.rep.estado == EN_VIVO) and g.posicion >= quieta
    # Varios saltos seguidos abren una sola sesión.
    pausa(100)
    n, antes = len(v.srv.rutas), g.posicion
    for _ in range(3):
        g.saltar(60)
    assert hasta(lambda: g.rep and g.rep.estado == EN_VIVO) and len(v.srv.rutas) == n + 1
    assert timedelta(seconds=179) < g.posicion - antes < timedelta(seconds=185)
    g.ir_a(h(10))  # hueco: va al siguiente tramo
    assert hasta(lambda: g.rep and g.rep.estado == EN_VIVO) and h(12) <= g.posicion < h(12, 0, 5)
    # Otra cámara conserva la hora; otro día no tiene nada.
    g.camara.setCurrentIndex(1)
    g.cambiar(clave=k2)
    assert hasta(lambda: g._busqueda is None) and g.posicion.hour == 12 and len(g.tramos) == 1
    g.fecha.setDate(date(2026, 12, 10))
    assert hasta(lambda: g._busqueda is None) and "No hay grabaciones" in g.pantalla.texto
    assert not g.b_play.isEnabled()
    v.nucleo.eliminar_dispositivo(v.d.id)
    assert hasta(lambda: not v.extras)


def test_linea_tiempo_zoom(visor):
    v = visor
    v._ver_grabaciones(v.nucleo.camaras(v.d.id)[0])
    li = v.extras[0].linea
    li._encuadrar(3600, 3600)
    assert (li.desde, li.hasta) == (3600, 7200)
    assert abs(li._s(li._x(5000)) - 5000) < 0.01
    li.poner_cursor(20000)
    assert li.desde <= 20000 <= li.hasta and li.hasta - li.desde == 3600
    li._encuadrar(90000, 10)
    assert li.hasta == 86400 and li.hasta - li.desde == 600
    li.ver_todo()
    assert (li.desde, li.hasta) == (0, 86400)


def test_informe(visor, tmp_path):
    ahora = datetime.now().replace(microsecond=0)
    visor.web.archivos = [(1, ahora - timedelta(hours=3), ahora), (1, ahora - timedelta(hours=2), ahora - timedelta(minutes=110), "movimiento")]
    visor.srv.acepta_scale = True
    visor.web.alarmas = [(ahora - timedelta(minutes=5), "motionStart/3")]
    destino = tmp_path / "i.txt"
    import threading
    t = threading.Thread(target=probar_todos, args=(visor.nucleo.config, str(destino)))
    t.start()
    assert hasta(lambda: not t.is_alive(), 120)
    texto = destino.read_text("utf-8")
    assert "Modelo: SIM" in texto and "1280x720" in texto and "ERROR" not in texto
    assert "Exportación de 20 s a x4: " in texto and "h264 1280x720" in texto
    assert "Búsqueda //recordType.meta.std-cgi.com/AllEvent: 1 archivos" in texto and "Velocidad (normal): " in texto
    assert "Registro log.std-cgi.com/Alarm: 1 entradas" in texto and "metaId: log.hikvision.com/Alarm/motionStart/3 (1)" in texto
    assert re.search(r"Velocidad \(Scale 4\): [\d.]+ s de vídeo en [\d.]+ s \(x[34]", texto)
    for secreto in ("127.0.0.1", visor.srv.clave, "NVR", "admin"):
        assert secreto not in texto


def exportar(s, tmp_path, tramos, ini, fin, marca="hikvision", clave=None):
    d = Dispositivo("n", marca, "127.0.0.1", s.puerto)
    e = Exportador(Fuente([]), Acceso(), lambda a, b: d.url_grabacion(1, clave or s.clave, a, b),
                   tramos, ini, fin, tmp_path, "Patio/1")
    e.start()
    return e


def revisar(ruta):
    """Duración en segundos, comprobando que se decodifica entero y en orden."""
    with av.open(str(ruta)) as c:
        v = c.streams.video[0]
        marcas = [float(f.pts * v.time_base) for f in c.decode(v)]
        assert marcas[0] == 0 and all(b > a for a, b in zip(marcas, marcas[1:]))
        assert (v.codec_context.width, v.codec_context.height) == (1280, 720)
        return marcas[-1], v.codec_context.codec_tag


@pytest.mark.parametrize("marca,codec,tag", [("hikvision", "h264", "avc1"), ("dahua", "hevc", "hvc1")])
def test_exporta_y_omite_huecos(servidor, tmp_path, marca, codec, tag):
    s = servidor(codec=codec)
    s.prisa = 4
    tramos = [Tramo(h(8), h(8, 0, 6)), Tramo(h(10), h(11))]
    e = exportar(s, tmp_path, tramos, h(8, 0, 2), h(10, 0, 8), marca)
    e.join(30)
    assert e.estado == TERMINADO and e.avance == 1 and len(s.rutas) == 2
    assert [f.name for f in tmp_path.iterdir()] == ["Patio_1_2026-12-16_08-00-02.mp4"]
    dura, t = revisar(e.archivos[0])
    assert abs(dura - 12) < 0.5 and abs(e.segundos - dura) < 0.2 and t == tag


def test_exportar_con_corte_silencio_y_cancelar(servidor, tmp_path, monkeypatch):
    monkeypatch.setattr("visorcam.motor.ESPERA_LECTURA", 1.0)
    s = servidor()
    s.prisa, s.calla_al_final = 4, True
    e = exportar(s, tmp_path, [Tramo(h(8), h(9))], h(8), h(8, 0, 30))
    assert esperar(lambda: e.segundos > 5)
    s.cortar()
    e.join(40)
    assert e.estado == TERMINADO and len(s.rutas) == 2
    assert abs(revisar(e.archivos[0])[0] - 30) < 1
    e = exportar(s, tmp_path / "b", [Tramo(h(8), h(9))], h(8), h(9))
    assert esperar(lambda: e.segundos > 2) and list((tmp_path / "b").iterdir())
    e.detener()
    e.join(5)
    assert not e.is_alive() and not list((tmp_path / "b").iterdir()) and e.resumen == "Exportación cancelada"


def test_exportar_fallos(servidor, tmp_path, monkeypatch):
    s = servidor()
    s.prisa = 4
    tramos = [Tramo(h(8), h(9))]
    e = exportar(s, tmp_path, tramos, h(8), h(8, 1), clave="mala")
    e.join(10)
    assert s.rechazos == 1 and "permiso" in e.resumen and not list(tmp_path.iterdir())
    estorbo = tmp_path / "archivo"
    estorbo.write_text("x")
    e = exportar(s, estorbo, tramos, h(8), h(8, 1))
    e.join(10)
    assert "No se pudo exportar: no se pudo crear" in e.resumen
    # El equipo desaparece a medias: se conserva lo recibido.
    e = exportar(s, tmp_path / "c", tramos, h(8), h(8, 30))
    assert esperar(lambda: e.segundos > 4)
    s.cerrar()
    e.join(40)
    assert "incompleto" in e.resumen and revisar(e.archivos[0])[0] > 3


def test_ventana_exporta(visor, tmp_path):
    v = visor
    v.srv.prisa = 4
    v._ver_grabaciones(v.nucleo.camaras(v.d.id)[0])
    g = v.extras[0]
    g.fecha.setDate(DIA)
    assert hasta(lambda: g.tramos) and not g.b_inicio.isEnabled() and not g.b_exportar.isEnabled()
    g.ir_a(h(8, 30))
    g.alternar()
    QTest.keyClick(g, Qt.Key.Key_I)
    g.saltar(10)
    g.alternar()
    QTest.keyClick(g, Qt.Key.Key_F)
    assert (g.inicio, g.fin) == (h(8, 30), h(8, 30, 10)) and "00:00:10" in g.fragmento.text()
    assert g.linea.marcas == (30600, 30610)
    g.exportar()
    assert hasta(lambda: g.progreso.isVisible() and g.progreso.value() > 100)
    assert g.b_exportar.text() == "Cancelar exportación"
    assert hasta(lambda: v.nucleo.exportador is None) and "Fragmento guardado" in g.fragmento.text()
    assert abs(revisar(next((tmp_path / "salida/Exportaciones").glob("*.mp4")))[0] - 10) < 0.5
    g.exportar()
    pausa(1500)
    g.exportar()  # con una en curso, el botón cancela
    assert v.nucleo.exportador is None and hasta(
        lambda: len(list((tmp_path / "salida/Exportaciones").iterdir())) == 1)
    g.ir_a(h(8, 40))
    g.alternar()
    g.marcar("inicio")  # posterior al fin: lo anula
    assert g.fin is None and not g.b_exportar.isEnabled()
    g.fecha.setDate(date(2026, 12, 15))
    assert g.inicio is None and g.linea.marcas == (None, None)


def test_sincronia_espera_a_la_lenta_y_la_reengancha(servidor, monkeypatch):
    monkeypatch.setattr("visorcam.grabaciones.ESPERA_SINCRO", 2.0)
    s = servidor()
    s.demora = {2: 4.0}  # el canal 2 tarda en responder la primera vez
    d = Dispositivo("n", "hikvision", "127.0.0.1", s.puerto)
    sincro = Sincronia(h(8), 2)
    reps = []
    for canal in (1, 2):
        r = Reproductor(Fuente([]), Acceso(), lambda a, b, c=canal: d.url_grabacion(c, s.clave, a, b),
                        [Tramo(h(7), h(9))], h(8), sincro)
        r.objetivo = (320, 180)
        r.start()
        reps.append(r)
    assert esperar(lambda: reps[0].hay_imagen or reps[0].captura() is not None)
    time.sleep(0.5)
    assert not sincro.en_marcha and reps[0].posicion < h(8, 0, 1)  # quieta esperando a la otra
    t0 = time.monotonic()
    while not sincro.en_marcha:
        sincro.revisar()
        time.sleep(0.02)
    assert 1.5 < time.monotonic() - t0 < 3.5  # no esperó a la lenta más de lo previsto
    # La lenta llega con retraso, se vuelve a pedir por delante del reloj y se alinea.
    assert esperar(lambda: reps[1]._resincros == 1 and reps[1].estado == EN_VIVO, 20)
    time.sleep(1.5)
    for r in reps:
        assert abs((r.posicion - sincro.ahora()).total_seconds()) < 0.4
    for r in reps:
        r.detener()


def test_varias_camaras(visor):
    v = visor
    v.web.archivos += [(2, h(12, 0, 20), h(12, 30))]
    k1, k2 = v.nucleo.camaras(v.d.id)
    v._ver_grabaciones(k1)
    g = v.extras[0]
    g.fecha.setDate(DIA)
    assert hasta(lambda: g.tramos) and not g.b_retirar.isEnabled()
    g.ir_a(h(12))
    assert hasta(lambda: g.rep and g.rep.estado == EN_VIVO)
    g.agregar(k2)  # sigue reproduciendo, ahora con las dos
    assert len(g.vistas) == 2 and g.sel.clave == k2 and g.b_retirar.isEnabled()
    assert "NVR" in g.vistas[0].pantalla.titulo and g.vistas[1].pantalla.marcada
    assert hasta(lambda: g.vistas[1].rep and g.vistas[0].rep and g.sincro)
    assert len(g.linea.carriles) == 2 and g.linea.carril == 1
    # La cámara 2 aún no grabó a esa hora: espera sin conexión y entra cuando le toca.
    assert hasta(lambda: g.vistas[1].rep and g.vistas[1].rep.estado == ESPERANDO
                 and "Sin grabación" in g.vistas[1].pantalla.texto)
    assert hasta(lambda: all(x.rep and x.rep.estado == EN_VIVO for x in g.vistas) and g.posicion > h(12, 0, 21), 40)
    pausa(1500)
    for x in g.vistas:
        assert abs((x.rep.posicion - g.sincro.ahora()).total_seconds()) < 0.4
        assert x.pantalla.imagen is not None
    QTest.mouseClick(g.vistas[0].pantalla, Qt.MouseButton.LeftButton)
    assert g.sel is g.vistas[0] and g.camara.currentData() == k1 and g.linea.carril == 0
    g.alternar()
    assert g.sincro is None and all(x.rep is None for x in g.vistas)
    g.retirar(g.vistas[1])
    assert len(g.vistas) == 1 and g.vistas[0].pantalla.titulo == "" and len(g.linea.carriles) == 1


def test_exporta_rapido_y_sin_escala_si_solo_envia_claves(servidor, tmp_path):
    s = servidor()
    s.acepta_scale = True
    d = Dispositivo("n", "hikvision", "127.0.0.1", s.puerto)
    url = lambda a, b: d.url_grabacion(1, s.clave, a, b)  # noqa: E731
    t0 = time.monotonic()
    e = Exportador(Fuente([]), Acceso(), url, [Tramo(h(8), h(9))], h(8), h(8, 0, 20), tmp_path / "a", "c", 4)
    e.start()
    e.join(40)
    assert e.estado == TERMINADO and time.monotonic() - t0 < 12 and s.escalas == [4.0]
    dura, _ = revisar(e.archivos[0])
    assert abs(dura - 20) < 1.5
    with av.open(str(e.archivos[0])) as c:
        assert c.streams.video[0].frames > 250  # todas las imágenes, no solo las clave
    s.solo_claves = True
    e = Exportador(Fuente([]), Acceso(), url, [Tramo(h(8), h(9))], h(8), h(8, 0, 6), tmp_path / "b", "c", 4)
    e.start()
    e.join(40)
    assert e.estado == TERMINADO and e.escala == 1 and s.escalas[-2:] == [4.0, 1.0]
    assert abs(revisar(e.archivos[0])[0] - 6) < 1


def test_ventana_a_velocidad(visor):
    v = visor
    v.srv.acepta_scale = True
    k1, k2 = v.nucleo.camaras(v.d.id)
    v._ver_grabaciones(k1)
    g = v.extras[0]
    g.fecha.setDate(DIA)
    assert hasta(lambda: g.tramos)
    g.agregar(k2)
    g.ir_a(h(8, 1))
    assert hasta(lambda: g.sincro and g.sincro.en_marcha and all(x.rep.estado == EN_VIVO for x in g.vistas))
    QTest.keyClick(g, Qt.Key.Key_BracketRight)
    QTest.keyClick(g, Qt.Key.Key_BracketRight)
    assert g.velocidad.currentData() == 4
    assert hasta(lambda: g.sincro and g.sincro.velocidad == 4 and g.sincro.en_marcha
                 and all(x.rep and x.rep.estado == EN_VIVO for x in g.vistas))
    assert v.srv.escalas[-2:] == [4.0, 4.0]
    pausa(1000)
    antes, t0 = g.sincro.ahora(), time.monotonic()
    pausa(2000)
    ritmo = (g.sincro.ahora() - antes).total_seconds() / (time.monotonic() - t0)
    assert 3.8 < ritmo < 4.2
    for x in g.vistas:
        assert abs((x.rep.posicion - g.sincro.ahora()).total_seconds()) < 1.5  # 0,4 s reales a x4
        assert x.rep._resincros == 0


def test_intervalos_de_movimiento():
    from visorcam.grabaciones import intervalos, recortar
    ev = [(h(8, 0, 10), "inicio", 1), (h(8, 0, 20), "fin", 1), (h(8, 0, 26), "inicio", 1), (h(8, 0, 30), "fin", 1),
          (h(0, 0, 10), "fin", 2), (h(23, 59, 50), "inicio", 2), (h(9), "inicio", 1), (h(9), "inicio", 1)]
    r = intervalos(ev, h(0), h(0, dia=17))
    # 5 s de margen: los dos primeros se juntan; el que no tiene fin dura 30 s.
    assert r[1] == [Tramo(h(8, 0, 5), h(8, 0, 35)), Tramo(h(8, 59, 55), h(9, 0, 35))]
    assert r[2] == [Tramo(h(0), h(0, 0, 15)), Tramo(h(23, 59, 45), h(0, dia=17))]
    assert recortar(r[1], [Tramo(h(8, 0, 30), h(9))]) == [Tramo(h(8, 0, 30), h(8, 0, 35)), Tramo(h(8, 59, 55), h(9))]


def test_solo_movimiento(visor):
    v = visor
    w = v.web
    w.alarmas = [(h(8, 10), "motionStart/1"), (h(8, 10, 20), "motionStop/1"), (h(12, 30), "motionStart/1"),
                 (h(12, 30, 10), "motionStop/1"), (h(8, 20), "motionStart/2"), (h(8, 20, 10), "motionStop/2")]
    w.alarmas += [(h(14) + timedelta(seconds=i), "motionStart/7") for i in range(100)]  # otras cámaras: varias páginas
    k1, k2 = v.nucleo.camaras(v.d.id)
    v._ver_grabaciones(k1)
    g = v.extras[0]
    g.fecha.setDate(DIA)
    assert hasta(lambda: g.tramos)
    g.agregar(k2)
    assert hasta(lambda: g._busqueda is None)
    v.srv.acepta_scale = True
    g.velocidad.setCurrentIndex(2)  # x4, para no esperar tanto
    g.ir_a(h(8, 0, 30))
    assert hasta(lambda: g.rep and g.rep.estado == EN_VIVO)
    QTest.keyClick(g, Qt.Key.Key_M)  # sigue reproduciendo, ya solo con movimiento
    assert g.b_mov.isChecked()
    assert hasta(lambda: g._busqueda is None and g.sincro and g.vistas[0].rep)
    consultas = sum(p == "/ISAPI/ContentMgmt/logSearch" for p in w.peticiones)
    assert consultas == 27  # 25 horas (el día y 30 s antes) y 2 páginas más a las 14, una vez para las dos
    assert g.vistas[0].movimiento == [Tramo(h(8, 9, 55), h(8, 10, 25)), Tramo(h(12, 29, 55), h(12, 30, 15))]
    assert g.linea.movimiento[1] == [((8 * 3600 + 20 * 60 - 5), (8 * 3600 + 20 * 60 + 15))]
    assert h(8, 9, 55) <= g.posicion < h(8, 10, 5)  # saltó al primer movimiento
    # Al acabar el de la cámara 1 salta al de la 2, y después al siguiente de la 1.
    assert hasta(lambda: g.posicion > h(8, 20) and g.vistas[1].rep and g.vistas[1].rep.estado == EN_VIVO, 40)
    assert hasta(lambda: g.posicion > h(12, 29, 55), 40)
    g.b_mov.setChecked(False)
    assert g.linea.movimiento == [[], []] and g.todos[0] == Tramo(h(8), h(9))


def test_registro_por_horas_con_tope(web):
    from visorcam.grabaciones import movimiento_dia
    w = web()
    w.tope_registro = 100  # el equipo corta cada búsqueda en 100 entradas
    # 3 detecciones por cámara y hora, en 4 cámaras: 576 entradas en el día.
    for hora in range(24):
        for c in range(1, 5):
            for k in range(3):
                t = h(hora, 10 + 15 * k, c)
                w.alarmas += [(t, f"motionStart/{c}"), (t + timedelta(seconds=20), f"motionStop/{c}")]
    w.alarmas.append((h(0, dia=17), "motionStart/1"))  # justo en el borde del día siguiente
    d = Dispositivo("n", "hikvision", "127.0.0.1", puerto_web=w.puerto, canales=4)
    r = movimiento_dia(Web(d, w.clave, Acceso()), [1, 2, 3, 4], DIA)
    assert [len(r[c]) for c in (1, 2, 3, 4)] == [72] * 4
    assert r[4][-1] == Tramo(h(23, 40, 4) - timedelta(seconds=5), h(23, 40, 29))
