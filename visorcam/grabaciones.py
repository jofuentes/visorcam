"""Grabaciones guardadas en el NVR: búsqueda por HTTP, reproducción y exportación por RTSP.

No depende de Qt. Todas las horas son las del reloj del equipo, sin zona horaria.
"""

from __future__ import annotations

import hashlib
import http.client
import os
import re
import ssl
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

import av
import av.error

from .modelo import Dispositivo
from .motor import (
    CONECTANDO, DETENIDO, EN_VIVO, RECHAZADO, REINTENTANDO, Acceso, Fallo, Flujo, Fuente, _Detenido, _Hilo,
    clasificar, nombre_seguro, ruta_libre,
)

TERMINADO = "terminado"
ESPERANDO = "esperando"  # esta cámara no grabó a la hora del reloj común
ESPERA_WEB = 10.0
HUECO_MIN = timedelta(seconds=5)  # los archivos consecutivos dejan huecos de 1 o 2 segundos
MARGEN_FIN = timedelta(seconds=10)
# El vídeo empieza en el fotograma clave cercano a la hora pedida, no en ella: la
# posición calculada puede diferir de la real en lo que dura un grupo de imágenes.
MARGEN_CLAVE = timedelta(seconds=5)
# Con varias cámaras, cada una se pide con esta ventaja sobre el reloj común: cubre lo
# que tarda el NVR en enviar la primera imagen (hasta unos 4,5 s en los equipos probados).
ADELANTO = timedelta(seconds=6)
RETRASO_MAX = 1.5  # segundos que una cámara puede ir por detrás del reloj común
ESPERA_SINCRO = 6.0  # no se espera más a la cámara más lenta para arrancar
VELOCIDADES = (1, 2, 4, 8)
MARGEN_MOVIMIENTO = timedelta(seconds=5)  # antes y después de cada detección
MOVIMIENTO_SIN_FIN = timedelta(seconds=30)  # si el registro no dice cuándo acabó
ESCALA_EXPORTAR = 4  # Hikvision envía así unas 4 veces más rápido, sin perder imágenes


@dataclass(frozen=True)
class Tramo:
    inicio: datetime
    fin: datetime


def unir(tramos: list[Tramo], desde: datetime, hasta: datetime) -> list[Tramo]:
    """Recorta al intervalo, ordena y junta los archivos contiguos."""
    salida: list[Tramo] = []
    for t in sorted(tramos, key=lambda t: t.inicio):
        ini, fin = max(t.inicio, desde), min(t.fin, hasta)
        if fin <= ini:
            continue
        if salida and ini - salida[-1].fin <= HUECO_MIN:
            salida[-1] = Tramo(salida[-1].inicio, max(salida[-1].fin, fin))
        else:
            salida.append(Tramo(ini, fin))
    return salida


def tramo_desde(tramos: list[Tramo], momento: datetime) -> Tramo | None:
    """El tramo que contiene ese momento o, si no hay vídeo ahí, el siguiente."""
    return next((t for t in tramos if t.fin > momento), None)


# ----------------------------------------------------------------- HTTP
class Web:
    """Peticiones HTTP al equipo con Digest y un solo intento de contraseña.

    No se usa urllib: ante un 401 reintenta varias veces y el equipo bloquearía
    la IP. Tampoco se acepta Basic, que enviaría la contraseña legible.
    """

    def __init__(self, disp: Dispositivo, clave: str, acceso: Acceso):
        self.disp, self.clave, self.acceso = disp, clave, acceso

    def pedir(self, metodo: str, ruta: str, cuerpo: str = "") -> str:
        a = self.acceso
        if not a.verificado:
            with a.turno:
                self._comprobar()
                if not a.verificado:
                    try:
                        texto = self._pedir(metodo, ruta, cuerpo)
                    except Fallo as e:
                        a.rechazado = a.rechazado or e.tipo == "auth"
                        raise
                    a.verificado = True
                    return texto
        self._comprobar()
        return self._pedir(metodo, ruta, cuerpo)

    def _comprobar(self) -> None:
        if self.acceso.rechazado or self.acceso.sin_grabaciones:
            raise Fallo("auth", "El equipo no aceptó el usuario para ver grabaciones")

    def _pedir(self, metodo: str, ruta: str, cuerpo: str) -> str:
        puerto = self.disp.puerto_web
        try:
            estado, retos, texto = self._enviar(metodo, ruta, cuerpo, None)
            if estado == 401:
                cab = next((c for r in retos if (c := self._digest(r, metodo, ruta))), None)
                if cab is None:
                    raise Fallo("datos", "El equipo no ofrece acceso web seguro (Digest)")
                estado, _, texto = self._enviar(metodo, ruta, cuerpo, cab)
        except (OSError, http.client.HTTPException):
            raise Fallo("red", f"El puerto web {puerto} del equipo no responde") from None
        if estado == 401:
            self.acceso.sin_grabaciones = True
            raise Fallo("auth", "El equipo no aceptó el usuario para ver grabaciones")
        if estado == 403:
            raise Fallo("permiso", "El usuario no tiene permiso para buscar grabaciones")
        if 300 <= estado < 400:
            raise Fallo("datos", "El equipo exige HTTPS: edítalo y pon su puerto web HTTPS (443)")
        if estado != 200:
            m = re.search(r"<subStatusCode>([^<]+)", texto)  # Hikvision explica el motivo
            motivo = f", {m[1].strip()}" if m else ""
            raise Fallo(f"http{estado}", f"El equipo rechazó la consulta (HTTP {estado}{motivo})")
        return texto

    def _enviar(self, metodo, ruta, cuerpo, autorizacion):
        d = self.disp
        if d.puerto_web in (443, 8443):
            # Los equipos traen certificado autofirmado: no se puede verificar.
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            con = http.client.HTTPSConnection(d.host, d.puerto_web, timeout=ESPERA_WEB, context=ctx)
        else:
            con = http.client.HTTPConnection(d.host, d.puerto_web, timeout=ESPERA_WEB)
        try:
            cab = {"Content-Type": "application/xml"} if cuerpo else {}
            if autorizacion:
                cab["Authorization"] = autorizacion
            con.request(metodo, ruta, cuerpo.encode() or None, cab)
            r = con.getresponse()
            return r.status, r.headers.get_all("WWW-Authenticate") or [], r.read().decode("utf-8", "replace")
        finally:
            con.close()

    def _digest(self, reto: str, metodo: str, ruta: str) -> str | None:
        if not reto.lower().startswith("digest"):
            return None
        m = {k.lower(): a or b for k, a, b in re.findall(r'(\w+)\s*=\s*(?:"([^"]*)"|([^\s,"]+))', reto)}
        algoritmo = m.get("algorithm", "MD5")
        funcion = {"MD5": hashlib.md5, "SHA-256": hashlib.sha256}.get(algoritmo.upper())
        if not funcion or "nonce" not in m:
            return None

        def h(s: str) -> str:
            return funcion(s.encode()).hexdigest()

        usuario, realm, nonce = self.disp.usuario, m.get("realm", ""), m["nonce"]
        ha1, ha2 = h(f"{usuario}:{realm}:{self.clave}"), h(f"{metodo}:{ruta}")
        partes = [f'username="{usuario}"', f'realm="{realm}"', f'nonce="{nonce}"', f'uri="{ruta}"',
                  f"algorithm={algoritmo}"]
        if "auth" in re.split(r"\s*,\s*", m.get("qop", "")):
            cn = os.urandom(8).hex()
            partes += ["qop=auth", "nc=00000001", f'cnonce="{cn}"',
                       f'response="{h(f"{ha1}:{nonce}:00000001:{cn}:auth:{ha2}")}"']
        else:
            partes.append(f'response="{h(f"{ha1}:{nonce}:{ha2}")}"')
        if "opaque" in m:
            partes.append(f'opaque="{m["opaque"]}"')
        return "Digest " + ", ".join(partes)


# ------------------------------------------------------------- búsqueda
def buscar_dia(web: Web, canal: int, dia: date) -> list[Tramo]:
    desde = datetime(dia.year, dia.month, dia.day)
    hasta = desde + timedelta(days=1)
    return unir(buscar(web, canal, desde, hasta - timedelta(seconds=1)), desde, hasta)


def buscar(web: Web, canal: int, desde: datetime, hasta: datetime, evento: str = "") -> list[Tramo]:
    """Archivos grabados. Con `evento` («VideoMotion» o «AllEvent»), solo los de eventos."""
    if web.disp.marca == "dahua":
        return _buscar_dahua(web, canal, desde, hasta, evento)
    return _buscar_hikvision(web, canal, desde, hasta, evento)


def leer_xml(texto: str) -> ET.Element:
    """XML sin espacios de nombres, que cambian según el firmware."""
    try:
        raiz = ET.fromstring(texto)
    except ET.ParseError:
        raise Fallo("datos", "El equipo respondió algo que no se entiende") from None
    for e in raiz.iter():
        e.tag = e.tag.rpartition("}")[2]
    return raiz


def leer_hora(texto: str) -> datetime:
    """Hora de pared del equipo: se ignora el sufijo de zona."""
    m = re.match(r"\s*(\d+)-(\d+)-(\d+)[T ](\d+):(\d+):(\d+)", texto or "")
    if not m:
        raise Fallo("datos", "El equipo respondió una hora que no se entiende")
    try:
        return datetime(*map(int, m.groups()))
    except ValueError:
        raise Fallo("datos", "El equipo respondió una hora que no se entiende") from None


def _buscar_hikvision(web: Web, canal: int, desde: datetime, hasta: datetime, evento: str = "") -> list[Tramo]:
    tramos: list[Tramo] = []
    busqueda, vistos = str(uuid.uuid4()).upper(), 0
    for _ in range(100):
        r = leer_xml(web.pedir("POST", "/ISAPI/ContentMgmt/search", (
            '<?xml version="1.0" encoding="utf-8"?><CMSearchDescription>'
            f"<searchID>{busqueda}</searchID><trackList><trackID>{canal}01</trackID></trackList>"
            f"<timeSpanList><timeSpan><startTime>{desde:%Y-%m-%dT%H:%M:%SZ}</startTime>"
            f"<endTime>{hasta:%Y-%m-%dT%H:%M:%SZ}</endTime></timeSpan></timeSpanList>"
            f"<maxResults>40</maxResults><searchResultPostion>{vistos}</searchResultPostion>"
            "<metadataList><metadataDescriptor>//recordType.meta.std-cgi.com"
            f"{'/' + evento if evento else ''}</metadataDescriptor>"
            "</metadataList></CMSearchDescription>")))
        hallados = r.findall(".//searchMatchItem")
        for it in hallados:
            tramos.append(Tramo(leer_hora(it.findtext(".//startTime")), leer_hora(it.findtext(".//endTime"))))
        vistos += len(hallados)
        if not hallados or (r.findtext("responseStatusStrg") or "").strip().upper() != "MORE":
            break
    return tramos


def _buscar_dahua(web: Web, canal: int, desde: datetime, hasta: datetime, evento: str = "") -> list[Tramo]:
    def cgi(accion: str, **p) -> str:
        consulta = urlencode({"action": accion, **p}).replace("+", "%20")
        return web.pedir("GET", f"/cgi-bin/mediaFileFind.cgi?{consulta}")

    m = re.search(r"result=(\d+)", cgi("factory.create"))
    if not m:
        raise Fallo("datos", "El equipo no permite buscar grabaciones")
    buscador, tramos = m[1], []
    filtro = {"condition.Flags[0]": "Event"} if evento else {}
    if evento == "VideoMotion":
        filtro["condition.Events[0]"] = "VideoMotion"
    try:
        try:
            cgi("findFile", object=buscador, **{
                "condition.Channel": canal,
                "condition.StartTime": f"{desde:%Y-%m-%d %H:%M:%S}",
                "condition.EndTime": f"{hasta:%Y-%m-%d %H:%M:%S}",
                "condition.Types[0]": "dav", **filtro})
        except Fallo as e:
            if e.tipo == "http400":  # así responde cuando no hay archivos
                return []
            raise
        for _ in range(100):
            items: dict[str, dict[str, str]] = {}
            texto = cgi("findNextFile", object=buscador, count=100)
            for i, campo, valor in re.findall(r"items\[(\d+)\]\.(\w+)=(.*)", texto):
                items.setdefault(i, {})[campo] = valor.strip()
            for it in items.values():
                if it.get("VideoStream", "Main").startswith("Main"):
                    tramos.append(Tramo(leer_hora(it.get("StartTime", "")), leer_hora(it.get("EndTime", ""))))
            if len(items) < 100:
                break
    finally:
        for accion in ("close", "destroy"):
            try:
                cgi(accion, object=buscador)
            except Fallo:
                pass
    return tramos


# ----------------------------------------------------------- movimiento
def movimiento_dia(web: Web, canales: list[int], dia: date) -> dict[int, list[Tramo]]:
    """Momentos con movimiento de cada canal ese día, con un margen a cada lado.

    Hikvision lo anota en su registro de alarmas aunque grabe de forma continua.
    En Dahua se buscan los archivos marcados como movimiento (sin probar con un equipo real).
    """
    desde = datetime(dia.year, dia.month, dia.day)
    hasta = desde + timedelta(days=1)
    if web.disp.marca == "dahua":
        return {c: unir(buscar(web, c, desde, hasta - timedelta(seconds=1), "VideoMotion"), desde, hasta)
                for c in canales}
    eventos = _registro_hikvision(web, desde - MOVIMIENTO_SIN_FIN, hasta)
    return {c: t for c, t in intervalos(eventos, desde, hasta).items() if c in canales}


def intervalos(eventos: list[tuple[datetime, str, int]], desde: datetime, hasta: datetime) -> dict[int, list[Tramo]]:
    """Empareja inicios y finales de movimiento por canal."""
    abiertos: dict[int, datetime] = {}
    salida: dict[int, list[Tramo]] = {}
    for momento, tipo, canal in sorted(eventos):
        lista = salida.setdefault(canal, [])
        if tipo == "inicio":
            abiertos.setdefault(canal, momento)
        elif canal in abiertos:
            lista.append(Tramo(abiertos.pop(canal), momento))
        else:  # empezó antes de lo consultado
            lista.append(Tramo(momento - MOVIMIENTO_SIN_FIN, momento))
    for canal, inicio in abiertos.items():
        salida[canal].append(Tramo(inicio, inicio + MOVIMIENTO_SIN_FIN))
    m = MARGEN_MOVIMIENTO
    return {c: unir([Tramo(t.inicio - m, t.fin + m) for t in lista], desde, hasta) for c, lista in salida.items()}


def recortar(tramos: list[Tramo], grabado: list[Tramo]) -> list[Tramo]:
    """Lo de `tramos` que además está grabado."""
    return unir([Tramo(max(a.inicio, b.inicio), min(a.fin, b.fin))
                 for a in tramos for b in grabado if a.inicio < b.fin and b.inicio < a.fin],
                datetime.min, datetime.max)


def _registro_hikvision(web: Web, desde: datetime, hasta: datetime) -> list[tuple[datetime, str, int]]:
    """Por horas: el equipo deja de responder entradas a partir de cierto número por búsqueda."""
    eventos, inicio = [], desde
    while inicio < hasta:
        fin = min(inicio + timedelta(hours=1), hasta)
        eventos += _registro_tramo(web, inicio, fin)
        inicio = fin
    return eventos


def _registro_tramo(web: Web, desde: datetime, hasta: datetime) -> list[tuple[datetime, str, int]]:
    eventos, busqueda, vistos = [], str(uuid.uuid4()).upper(), 0
    for _ in range(250):  # 10 000 entradas en una hora
        r = leer_xml(web.pedir("POST", "/ISAPI/ContentMgmt/logSearch", (
            '<?xml version="1.0" encoding="utf-8"?><CMSearchDescription>'
            f"<searchID>{busqueda}</searchID><metaId>log.std-cgi.com/Alarm</metaId>"
            f"<timeSpanList><timeSpan><startTime>{desde:%Y-%m-%dT%H:%M:%SZ}</startTime>"
            f"<endTime>{hasta:%Y-%m-%dT%H:%M:%SZ}</endTime></timeSpan></timeSpanList>"
            f"<maxResults>40</maxResults><searchResultPostion>{vistos}</searchResultPostion>"
            "</CMSearchDescription>")))
        hallados = r.findall(".//searchMatchItem")
        for it in hallados:
            # p. ej. «log.hikvision.com/Alarm/motionStart/13»
            m = re.search(r"/motion(Start|Stop)/(\d+)\s*$", it.findtext(".//metaId") or "", re.I)
            if m:
                tipo = "inicio" if m[1].lower() == "start" else "fin"
                momento = leer_hora(it.findtext(".//StartDateTime"))
                if desde <= momento < hasta:  # los bordes no se cuentan dos veces
                    eventos.append((momento, tipo, int(m[2])))
        vistos += len(hallados)
        if not hallados or (r.findtext("responseStatusStrg") or "").strip().upper() != "MORE":
            break
    return eventos


# --------------------------------------------------------- reproducción
class Sincronia:
    """Reloj común de varias reproducciones.

    Arranca cuando todas tienen su primera imagen, o cuando el NVR tarda demasiado
    con alguna. Desde ahí avanza a `velocidad` veces el tiempo real y cada
    reproductor muestra sus imágenes cuando el reloj llega a su hora.
    """

    def __init__(self, momento: datetime, esperados: int, velocidad: float = 1):
        self.momento, self.esperados, self.velocidad = momento, esperados, velocidad
        self.adelanto = ADELANTO * velocidad  # en tiempo de vídeo
        self.creada = time.monotonic()
        self._t0: float | None = None
        self._primero: float | None = None
        self._listos: set[int] = set()
        self._cerrojo = threading.Lock()

    @property
    def en_marcha(self) -> bool:
        return self._t0 is not None

    def ahora(self) -> datetime | None:
        with self._cerrojo:
            if self._t0 is None:
                return None
            return self.momento + timedelta(seconds=(time.monotonic() - self._t0) * self.velocidad)

    def listo(self, quien) -> None:
        with self._cerrojo:
            self._listos.add(id(quien))
            self._primero = self._primero or time.monotonic()
            if self._t0 is None and len(self._listos) >= self.esperados:
                self._t0 = time.monotonic()

    def saltar(self, momento: datetime) -> None:
        with self._cerrojo:
            self.momento, self._t0 = momento, time.monotonic()

    def revisar(self) -> None:
        """Lo llama la interfaz: no espera indefinidamente a una cámara lenta."""
        with self._cerrojo:
            if self._t0 is None:
                ahora = time.monotonic()
                if (self._primero and ahora - self._primero > ESPERA_SINCRO) or ahora - self.creada > 15:
                    self._t0 = ahora


class _Resincronizar(Exception):
    pass


class Reproductor(Flujo):
    """Reproduce desde un momento, a velocidad normal y saltando los huecos.

    Pausar o saltar es detener este y crear otro en `posicion`: así el NVR
    libera la sesión, que suele tener muy limitadas.
    """

    def __init__(self, fuente: Fuente, acceso: Acceso, url: Callable[[datetime, datetime], str],
                 tramos: list[Tramo], momento: datetime, sincro: Sincronia | None = None):
        super().__init__(fuente, acceso)
        self._url = url
        self._tramos = tramos
        self._tramo: Tramo | None = None
        self.posicion = momento
        self.sincro = sincro
        self.espera_hasta: datetime | None = None  # próxima grabación, si está en ESPERANDO
        self._resincros = 0
        self._mostrado = False
        self._atrasado = False  # va por detrás del reloj: se saltan imágenes hasta la próxima clave

    def run(self) -> None:
        try:
            self._reproducir()
        finally:
            if self.sincro:
                self.sincro.listo(self)  # una cámara que falla no frena a las demás

    def _reproducir(self) -> None:
        fallidos = 0
        while not self._fin.is_set():
            self._tramo = tramo_desde(self._tramos, self.posicion)
            if self._tramo is None:
                self.estado = TERMINADO
                return
            if self.sincro:
                if not self._esperar_tramo():
                    break
                ahora = self.sincro.ahora()
                if ahora is not None and ahora + self.sincro.adelanto > self.posicion:
                    self.posicion = ahora + self.sincro.adelanto
                    if self.posicion >= self._tramo.fin:
                        continue
            partida = self.posicion = max(self.posicion, self._tramo.inicio)
            cont, fallo, resincronizar = None, None, False
            try:
                cont = self._conectar()
                for _ in self._procesar(cont):
                    if self._fin.is_set():
                        break
            except _Detenido:
                break
            except _Resincronizar:
                resincronizar = True
            except Exception as e:
                fallo = clasificar(e)
            finally:
                if cont is not None:
                    try:
                        cont.close()
                    except Exception:
                        pass
            if self._fin.is_set():
                break
            if resincronizar:
                fallidos = 0
                continue
            if fallo and fallo.tipo == "auth":
                self.acceso.sin_grabaciones = True
                self.detalle, self.estado = "El usuario no tiene permiso de reproducción", RECHAZADO
                return
            avanzo = self.posicion - partida > timedelta(seconds=1)
            if avanzo and self._tramo.fin - self.posicion < MARGEN_FIN:
                # Al acabar, unos equipos cierran y otros solo dejan de enviar.
                self.posicion, fallidos = self._tramo.fin, 0
                continue
            fallidos = 0 if avanzo else fallidos + 1
            if fallidos >= 3:
                if fallo is None:  # responde bien, pero ahí no hay vídeo
                    self.posicion, fallidos = self._tramo.fin, 0
                    continue
                self.detalle, self.estado = self._explicar(fallo), DETENIDO
                return
            self.detalle = self._explicar(fallo) if fallo else "El equipo cortó la reproducción"
            self.estado = REINTENTANDO
            self._fin.wait(2.0 ** fallidos)
        self.estado = DETENIDO

    @staticmethod
    def _explicar(fallo: Fallo) -> str:
        if fallo.tipo == "canal":
            return "El equipo rechazó la reproducción (¿demasiadas a la vez?)"
        return str(fallo)

    def _esperar_tramo(self) -> bool:
        """Sin conexión mientras el reloj común no llegue a la próxima grabación."""
        s, inicio = self.sincro, self._tramo.inicio
        if inicio - (s.ahora() or s.momento) <= s.adelanto:
            return True
        self.estado, self.espera_hasta = ESPERANDO, inicio
        s.listo(self)
        while not self._fin.wait(0.1):
            ahora = s.ahora()
            if ahora is not None and inicio - ahora <= s.adelanto:
                break
        self.espera_hasta = None
        return not self._fin.is_set()

    def _conectar(self):
        self.estado = CONECTANDO
        self._mostrado = self._atrasado = False
        v = self.sincro.velocidad if self.sincro else 1
        self.fuente.cabeceras = f"Scale: {v:.1f}" if v != 1 else ""
        self.fuente.urls = [self._url(self.posicion, self._tramo.fin)]
        return super()._conectar()

    def _procesar(self, cont):
        video, _ = self._preparar(cont)
        errores, ultimo, reloj = 0, None, time.monotonic()
        for paquete in cont.demux(video):
            if paquete.size == 0:
                return
            if self._atrasado and not paquete.is_keyframe:
                # Sin tiempo para decodificarlo todo (p. ej. x8 con varias cámaras).
                yield
                continue
            try:
                frames = paquete.decode()
                errores = 0
            except av.error.InvalidDataError:
                errores += 1
                if errores > 100:
                    raise
                frames = []
            for frame in frames:
                delta = 0.0
                if frame.pts is not None:
                    t = float(frame.pts * video.time_base)
                    if ultimo is not None:
                        delta = t - ultimo
                        if not 0 <= delta < 10:  # salto de marcas, no de tiempo real
                            delta = 0.04
                    ultimo = t
                if self.sincro:
                    self.posicion += timedelta(seconds=delta)
                    if self._al_compas(frame):
                        return
                    self._publicar(frame)
                    continue
                reloj += delta
                # Algunos equipos envían más rápido que la realidad: aquí se frena.
                espera = reloj - time.monotonic()
                if espera > 0:
                    if self._fin.wait(espera):
                        return
                elif espera < -0.5:
                    reloj = time.monotonic()
                self.posicion += timedelta(seconds=delta)
                self._publicar(frame)
            yield


    def _al_compas(self, frame) -> bool:
        """Espera a que el reloj común llegue a este fotograma. True si se detuvo."""
        s = self.sincro
        if not self._mostrado:
            self._mostrado = True
            if s.ahora() is None:  # la primera imagen se ve ya, quieta hasta arrancar
                self._publicar(frame)
                s.listo(self)
        while True:
            ahora = s.ahora()
            if ahora is not None and ahora >= self.posicion:
                break
            falta = 0.05 if ahora is None else (self.posicion - ahora).total_seconds() / s.velocidad
            if self._fin.wait(min(max(falta, 0.002), 0.1)):
                return True
        retraso = (ahora - self.posicion).total_seconds() / s.velocidad  # en segundos reales
        self._atrasado = retraso > 0.3
        if retraso > RETRASO_MAX and (s.esperados > 1 or s.velocidad > 1) and self._resincros < 3:
            # El NVR la envía tarde: se pide de nuevo un poco por delante del reloj.
            self._resincros += 1
            self.posicion = ahora
            raise _Resincronizar
        return False


# ---------------------------------------------------------- exportación
class _SinEscala(Exception):
    pass


class Exportador(_Hilo):
    """Guarda en MP4, sin recomprimir, lo grabado entre dos horas.

    Con `escala` se pide al equipo que envíe más rápido. Los huecos sin grabación se omiten. El
    archivo lleva un nombre provisional hasta que está completo; si se cancela,
    se borra, y si falla a medias se conserva lo recibido.
    """

    inmediato = False

    def __init__(self, fuente: Fuente, acceso: Acceso, url: Callable[[datetime, datetime], str],
                 tramos: list[Tramo], inicio: datetime, fin: datetime, carpeta: Path, nombre: str,
                 escala: int = 1):
        super().__init__(fuente, acceso, "exportador")
        self.escala = escala
        self._escala_ok = False
        self.fuente.lectura = 4.0  # al acabar, algunos equipos dejan de enviar sin cerrar
        self._url = url
        self._tramos = unir(tramos, inicio, fin)
        self._tramo: Tramo | None = None
        self.inicio, self.posicion = inicio, inicio
        self.carpeta, self.nombre = Path(carpeta), nombre_seguro(nombre)
        self.archivos: list[Path] = []
        self.segundos = 0.0  # vídeo escrito
        self.resumen = ""  # resultado para el usuario
        self._salida = self._destino = self._parcial = self._formato = None
        self._reloj = 0.0  # segundos de vídeo en el archivo actual

    @property
    def formato(self) -> str:
        return "{} {}x{}".format(*self._formato[:3]) if self._formato else ""

    @property
    def avance(self) -> float:
        total = sum((t.fin - t.inicio).total_seconds() for t in self._tramos)
        pos = self.posicion
        hecho = sum((min(pos, t.fin) - t.inicio).total_seconds() for t in self._tramos if t.inicio < pos)
        return min(1.0, hecho / total) if total else 0.0

    def run(self) -> None:
        estado, problema = DETENIDO, ""
        try:
            problema = self._exportar()
            if not self._fin.is_set():
                self._cerrar_archivo()
                estado = DETENIDO if problema else TERMINADO
        except Exception as e:
            problema = str(clasificar(e))
        finally:
            self._descartar()
        if self._fin.is_set():
            for ruta in self.archivos:
                ruta.unlink(missing_ok=True)
            self.archivos = []
            self.resumen = "Exportación cancelada"
        elif self.archivos:
            donde = f"{self.archivos[0]}" + (f" y {len(self.archivos) - 1} más" if len(self.archivos) > 1 else "")
            self.resumen = f"Fragmento incompleto ({problema}): {donde}" if problema else f"Fragmento guardado: {donde}"
        else:
            self.resumen = f"No se pudo exportar: {problema or 'el equipo no envió vídeo'}"
            estado = DETENIDO
        self.detalle, self.estado = problema, estado

    def _exportar(self) -> str:
        """Recorre los tramos. Devuelve qué faltó, o vacío si está todo."""
        fallidos, problema = 0, ""
        while not self._fin.is_set():
            self._tramo = t = tramo_desde(self._tramos, self.posicion)
            if t is None:
                break
            partida = self.posicion = max(self.posicion, t.inicio)
            escrito, cont, fallo, sin_escala = self.segundos, None, None, False
            try:
                self.estado = CONECTANDO
                self.fuente.cabeceras = f"Scale: {self.escala:.1f}" if self.escala > 1 else ""
                self.fuente.urls = [self._url(partida, t.fin)]
                cont = self._conectar()
                for _ in self._procesar(cont):
                    if self._fin.is_set():
                        break
            except _Detenido:
                break
            except _SinEscala:
                sin_escala = True
            except Exception as e:
                fallo = clasificar(e)
            finally:
                if cont is not None:
                    try:
                        cont.close()
                    except Exception:
                        pass
            if self._fin.is_set():
                break
            if sin_escala:  # a esa velocidad solo envía imágenes clave: se repite a la normal
                self.escala, self.posicion = 1, partida
                continue
            if fallo and fallo.tipo == "fatal":
                return str(fallo)
            if fallo and fallo.tipo == "auth":
                self.acceso.sin_grabaciones = True
                return "el usuario no tiene permiso de reproducción"
            if self.segundos > escrito and t.fin - self.posicion <= MARGEN_CLAVE:
                self.posicion, fallidos = t.fin, 0
                continue
            fallidos = 0 if self.posicion - partida > timedelta(seconds=1) else fallidos + 1
            if fallidos >= 3:
                if fallo is None or t.fin - self.posicion <= MARGEN_FIN:  # ahí no hay más vídeo
                    if t.fin - self.posicion > MARGEN_FIN:
                        problema = f"falta vídeo desde las {self.posicion:%H:%M:%S}"
                    self.posicion, fallidos = t.fin, 0
                    continue
                return Reproductor._explicar(fallo)
            self.estado = REINTENTANDO
            self._fin.wait(2.0 ** fallidos)
        return problema

    def _procesar(self, cont):
        video = cont.streams.video[0]
        base = video.time_base
        ultimo, espera_clave = None, True
        for p in self._comprobar_escala(cont.demux(video)):
            if p.size == 0:
                return
            marca = p.dts if p.dts is not None else p.pts
            delta = 0.0
            if marca is not None:
                t = float(marca * base)
                if ultimo is not None:
                    delta = t - ultimo
                    if not 0 <= delta < 10:
                        delta = 0.04
                ultimo = t
            self.posicion += timedelta(seconds=delta)
            # Hay equipos que no respetan la hora final.
            if self.posicion >= self._tramo.fin + MARGEN_CLAVE:
                return
            if espera_clave:
                if not p.is_keyframe:
                    yield
                    continue
                espera_clave = False
                self._preparar_archivo(video)
                delta = 0.04 if self._reloj else 0.0
            self._reloj += delta
            self.segundos += delta
            adelanto = max(0, p.pts - p.dts) if None not in (p.pts, p.dts) else 0
            dts = max(round(self._reloj / base), self._ultimo_dts + 1)
            p.dts, p.pts = dts, dts + adelanto
            self._ultimo_dts = dts
            p.stream = self._destino
            try:
                self._salida.mux(p)
            except Exception:
                raise Fallo("fatal", "no se pudo escribir el archivo, ¿disco lleno?") from None
            self.estado = EN_VIVO
            yield

    def _comprobar_escala(self, paquetes):
        """Retiene los primeros paquetes hasta saber si llegan todas las imágenes.

        Algún equipo podría acelerar enviando solo las imágenes clave: entonces
        se repite a velocidad normal antes de escribir nada.
        """
        if self.escala == 1 or self._escala_ok:
            yield from paquetes
            return
        retenidos = []
        for p in paquetes:
            retenidos.append(p)
            if p.size == 0:
                break
            if not p.is_keyframe:
                self._escala_ok = True
                break
            if len(retenidos) >= 3:
                raise _SinEscala
        yield from retenidos
        yield from paquetes

    def _preparar_archivo(self, video) -> None:
        """Sigue en el mismo archivo salvo que la cámara cambiara de formato."""
        c = video.codec_context
        formato = (c.name, c.width, c.height, video.time_base)
        if self._salida is not None and formato == self._formato:
            return
        self._cerrar_archivo()
        try:
            self.carpeta.mkdir(parents=True, exist_ok=True)
            self._parcial = self.carpeta / f"{self.nombre}_{uuid.uuid4().hex[:8]}.parcial"
            self._salida = av.open(str(self._parcial), "w", format="mp4")
            self._destino = self._salida.add_stream_from_template(video)
            if c.name == "hevc":
                self._destino.codec_context.codec_tag = "hvc1"  # QuickTime no abre «hev1»
        except Exception:
            raise Fallo("fatal", "no se pudo crear el archivo") from None
        self._formato, self._reloj, self._ultimo_dts = formato, 0.0, -1

    def _cerrar_archivo(self) -> None:
        if self._salida is None:
            return
        salida, self._salida = self._salida, None
        try:
            salida.close()
            ruta = ruta_libre(self.carpeta, self.nombre, "mp4", self.inicio)
            self._parcial.rename(ruta)
        except Exception:
            raise Fallo("fatal", "no se pudo terminar el archivo, ¿disco lleno?") from None
        self._parcial = None
        self.archivos.append(ruta)

    def _descartar(self) -> None:
        try:
            if self._salida is not None:
                self._salida.close()
        except Exception:
            pass
        self._salida = None
        if self._parcial is not None:
            try:
                self._parcial.unlink(missing_ok=True)
            except OSError:
                pass
