import threading
import time

import av
import pytest
from conftest import esperar

from visorcam import motor
from visorcam.modelo import Config, Dispositivo, disposicion, disposicion_para
from visorcam.motor import EN_VIVO, RECHAZADO, Acceso, Flujo, Fuente, Grabador


def disp(s, marca="hikvision", **kw):
    return Dispositivo("Cam", marca, "127.0.0.1", s.puerto, "admin", **kw)


def ver(url, acceso=None, **kw):
    f = Flujo(Fuente(url if isinstance(url, list) else [url], **kw), acceso or Acceso())
    f.objetivo = (320, 320)
    f.start()
    return f


def test_urls():
    h = Dispositivo("a", "hikvision", "10.0.0.1")
    assert h.url(3, True, "p@s/s") == "rtsp://admin:p%40s%2Fs@10.0.0.1:554/Streaming/Channels/301"
    assert h.url(12, False, "x").endswith("/1202")
    d = Dispositivo("a", "dahua", "10.0.0.1")
    assert d.url(2, False, "x").endswith("/cam/realmonitor?channel=2&subtype=1")
    g = Dispositivo("a", "generico", usuario="u", url_principal="rtsp://h:8554/s?x=1")
    assert g.url(1, False, "c") == "rtsp://u:c@h:8554/s?x=1"


def test_disposiciones_cubren_sin_solapar():
    for n in ("1x1", "2x3", "8x8", "1+5", "1+7", "2+8"):
        filas, cols, celdas = disposicion(n)
        casillas = [(f + i, c + j) for f, c, a, b in celdas for i in range(a) for j in range(b)]
        assert len(casillas) == len(set(casillas)) == filas * cols
    for malo in ("0x1", "9x9", "", "x"):
        with pytest.raises(ValueError):
            disposicion(malo)
    assert [disposicion_para(n) for n in (1, 2, 5, 16, 17)] == ["1x1", "2x2", "3x3", "4x4", "5x5"]


def test_config_ida_y_vuelta(tmp_path):
    ruta = tmp_path / "c.json"
    c = Config(ruta)
    d = Dispositivo("NVR", canales=4)
    c.dispositivos[d.id] = d
    c.vistas["v"] = {"disposicion": "2x2", "celdas": [f"{d.id}/1", None]}
    assert c.poner_clave(d.id, "secreta")
    c.guardar()
    assert "secreta" not in ruta.read_text("utf-8")
    c2 = Config(ruta)
    assert c2.dispositivos == c.dispositivos and c2.clave(d.id) == "secreta"
    assert c2.camara(f"{d.id}/5") is None
    c2.borrar_dispositivo(d.id)
    assert c2.vistas["v"]["celdas"] == [None, None]


def test_config_danada_se_aparta(tmp_path):
    ruta = tmp_path / "c.json"
    ruta.write_text("{roto")
    assert Config(ruta).dispositivos == {}
    assert (tmp_path / "c.roto.json").read_text() == "{roto"


@pytest.mark.parametrize("marca,codec", [("hikvision", "h264"), ("dahua", "hevc")])
def test_ver(servidor, marca, codec):
    s = servidor(codec=codec)
    f = ver(disp(s, marca).url(1, False, s.clave))
    assert esperar(lambda: f.hay_imagen), f.detalle
    assert f.tomar_imagen().shape == (180, 320, 4)
    assert f.captura().shape == (360, 640, 3)
    assert esperar(lambda: 12 < f.fps < 18), f.fps
    assert f.estado == EN_VIVO
    f.detener()
    f.join(5)
    assert not f.is_alive()


def test_mala_clave_solo_un_intento_por_dispositivo(servidor):
    s = servidor()
    a = Acceso()
    fs = [ver(disp(s).url(c, False, "mala"), a) for c in range(1, 10)]
    assert esperar(lambda: all(f.estado == RECHAZADO for f in fs))
    assert s.rechazos == 1


def test_verificado_el_acceso_el_resto_abre_en_paralelo(monkeypatch):
    primera = threading.Event()
    juntos = threading.Barrier(4, timeout=5)
    resultados = []

    def abrir_falso(*_a):
        if not primera.is_set():
            time.sleep(0.5)  # los demás ya esperan el turno
            primera.set()
        else:
            juntos.wait()  # solo se supera si los cuatro abren a la vez

    monkeypatch.setattr(motor, "abrir", abrir_falso)
    a = Acceso()

    def conectar():
        try:
            Flujo(Fuente(["rtsp://x"]), a)._conectar()
            resultados.append("bien")
        except Exception as e:
            resultados.append(repr(e))

    hilos = [threading.Thread(target=conectar) for _ in range(5)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(10)
    assert resultados == ["bien"] * 5


def test_sin_substream_usa_principal(servidor):
    s = servidor()
    s.sin_substream = True
    d = disp(s)
    f = ver([d.url(1, False, s.clave), d.url(1, True, s.clave)])
    assert esperar(lambda: f.hay_imagen)
    assert f.captura().shape == (720, 1280, 3)
    f.detener()


def test_reconecta(servidor):
    s = servidor()
    f = ver(disp(s).url(1, False, s.clave))
    assert esperar(lambda: f.estado == EN_VIVO)
    s.cortar()
    assert esperar(lambda: f.estado != EN_VIVO)
    assert esperar(lambda: f.estado == EN_VIVO)
    f.detener()


@pytest.mark.parametrize("codec", ["h264", "hevc"])
def test_grabar_con_corte(servidor, tmp_path, codec):
    s = servidor(codec=codec)
    g = Grabador(Fuente([disp(s).url(1, True, s.clave)]), Acceso(), tmp_path, "Patio: 1/2")
    g.start()
    assert esperar(lambda: g.archivos)
    time.sleep(2)
    s.cortar()
    assert esperar(lambda: len(g.archivos) == 2)
    time.sleep(2)
    g.detener()
    g.join(5)
    for ruta in g.archivos:
        with av.open(str(ruta)) as c:
            t = [x.time for x in c.decode(video=0)]
        assert len(t) >= 15 and t == sorted(t) and 0.8 < t[-1] < 4


def test_errores_claros_y_sin_la_clave(servidor):
    s = servidor()
    assert motor.probar(disp(s).url(1, True, "mala"), "tcp") == (False, "Usuario o contraseña rechazados")
    assert motor.probar(disp(s).url(99, True, s.clave), "tcp") == (
        False, "El canal no existe en el dispositivo")
    s.cerrar()
    ok, msg = motor.probar(f"rtsp://a:secreta@127.0.0.1:{s.puerto}/x", "tcp")
    assert not ok and "secreta" not in msg


def test_gpu_o_respaldo(servidor):
    s = servidor()
    f = ver(disp(s).url(1, True, s.clave), gpu=True, hilos=4)
    assert esperar(lambda: f.hay_imagen), f.detalle
    f.detener()
