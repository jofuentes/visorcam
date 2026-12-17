"""Grabaciones guardadas en el NVR: búsqueda por HTTP y reproducción por RTSP.

No depende de Qt. Todas las horas son las del reloj del equipo, sin zona horaria.
"""

from __future__ import annotations

import hashlib
import http.client
import os
import re
import ssl
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable
from urllib.parse import urlencode

import av.error

from .modelo import Dispositivo
from .motor import (
    CONECTANDO, DETENIDO, RECHAZADO, REINTENTANDO, Acceso, Fallo, Flujo, Fuente, _Detenido, clasificar,
)

TERMINADO = "terminado"
ESPERA_WEB = 10.0
HUECO_MIN = timedelta(seconds=5)  # los archivos consecutivos dejan huecos de 1 o 2 segundos
MARGEN_FIN = timedelta(seconds=10)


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
            raise Fallo(f"http{estado}", f"El equipo rechazó la consulta (HTTP {estado})")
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


def buscar(web: Web, canal: int, desde: datetime, hasta: datetime) -> list[Tramo]:
    if web.disp.marca == "dahua":
        return _buscar_dahua(web, canal, desde, hasta)
    return _buscar_hikvision(web, canal, desde, hasta)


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


def _buscar_hikvision(web: Web, canal: int, desde: datetime, hasta: datetime) -> list[Tramo]:
    tramos: list[Tramo] = []
    busqueda, vistos = str(uuid.uuid4()).upper(), 0
    for _ in range(100):
        r = leer_xml(web.pedir("POST", "/ISAPI/ContentMgmt/search", (
            '<?xml version="1.0" encoding="utf-8"?><CMSearchDescription>'
            f"<searchID>{busqueda}</searchID><trackList><trackID>{canal}01</trackID></trackList>"
            f"<timeSpanList><timeSpan><startTime>{desde:%Y-%m-%dT%H:%M:%SZ}</startTime>"
            f"<endTime>{hasta:%Y-%m-%dT%H:%M:%SZ}</endTime></timeSpan></timeSpanList>"
            f"<maxResults>40</maxResults><searchResultPostion>{vistos}</searchResultPostion>"
            "<metadataList><metadataDescriptor>//recordType.meta.std-cgi.com</metadataDescriptor>"
            "</metadataList></CMSearchDescription>")))
        hallados = r.findall(".//searchMatchItem")
        for it in hallados:
            tramos.append(Tramo(leer_hora(it.findtext(".//startTime")), leer_hora(it.findtext(".//endTime"))))
        vistos += len(hallados)
        if not hallados or (r.findtext("responseStatusStrg") or "").strip().upper() != "MORE":
            break
    return tramos


def _buscar_dahua(web: Web, canal: int, desde: datetime, hasta: datetime) -> list[Tramo]:
    def cgi(accion: str, **p) -> str:
        consulta = urlencode({"action": accion, **p}).replace("+", "%20")
        return web.pedir("GET", f"/cgi-bin/mediaFileFind.cgi?{consulta}")

    m = re.search(r"result=(\d+)", cgi("factory.create"))
    if not m:
        raise Fallo("datos", "El equipo no permite buscar grabaciones")
    buscador, tramos = m[1], []
    try:
        try:
            cgi("findFile", object=buscador, **{
                "condition.Channel": canal,
                "condition.StartTime": f"{desde:%Y-%m-%d %H:%M:%S}",
                "condition.EndTime": f"{hasta:%Y-%m-%d %H:%M:%S}",
                "condition.Types[0]": "dav"})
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


# --------------------------------------------------------- reproducción
class Reproductor(Flujo):
    """Reproduce desde un momento, a velocidad normal y saltando los huecos.

    Pausar o saltar es detener este y crear otro en `posicion`: así el NVR
    libera la sesión, que suele tener muy limitadas.
    """

    def __init__(self, fuente: Fuente, acceso: Acceso, url: Callable[[datetime, datetime], str],
                 tramos: list[Tramo], momento: datetime):
        super().__init__(fuente, acceso)
        self._url = url
        self._tramos = tramos
        self._tramo: Tramo | None = None
        self.posicion = momento

    def run(self) -> None:
        fallidos = 0
        while not self._fin.is_set():
            self._tramo = tramo_desde(self._tramos, self.posicion)
            if self._tramo is None:
                self.estado = TERMINADO
                return
            partida = self.posicion = max(self.posicion, self._tramo.inicio)
            cont, fallo = None, None
            try:
                cont = self._conectar()
                for _ in self._procesar(cont):
                    if self._fin.is_set():
                        break
            except _Detenido:
                break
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

    def _conectar(self):
        self.estado = CONECTANDO
        self.fuente.urls = [self._url(self.posicion, self._tramo.fin)]
        return super()._conectar()

    def _procesar(self, cont):
        video, _ = self._preparar(cont)
        errores, ultimo, reloj = 0, None, time.monotonic()
        for paquete in cont.demux(video):
            if paquete.size == 0:
                return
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
