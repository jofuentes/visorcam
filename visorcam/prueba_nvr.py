"""`VisorCam --probar-grabaciones informe.txt`: comprueba los NVR guardados.

Solo consulta y reproduce unos segundos. El informe no lleva direcciones,
usuarios, contraseñas ni nombres de equipos.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter

import av
import tempfile
import time
from datetime import datetime, timedelta, timezone

from .grabaciones import ESCALA_EXPORTAR, Exportador, Reproductor, Web, buscar, buscar_dia, leer_hora, leer_xml, unir
from .modelo import Config, Dispositivo
from .motor import EN_VIVO, Acceso, Fallo, Fuente, clasificar


def probar_todos(config: Config, destino: str) -> int:
    with open(destino, "w", encoding="utf-8") as f:
        def anotar(texto: str) -> None:
            f.write(texto + "\n")
            f.flush()

        equipos = [d for d in config.dispositivos.values() if d.tiene_grabaciones]
        anotar(f"Equipos que se pueden probar: {len(equipos)}")
        for i, d in enumerate(equipos, 1):
            anotar(f"\n== Equipo {i}: {d.marca}, {d.canales} canales, puerto web {d.puerto_web}")
            try:
                _probar(d, config.clave(d.id), anotar)
            except Exception as e:
                anotar(f"ERROR: {clasificar(e)}")
        anotar("\nFin de la prueba")
    return 0


def _probar(d: Dispositivo, clave: str, anotar) -> None:
    acceso = Acceso()
    web = Web(d, clave, acceso)
    reloj, utc = _hora(web)
    anotar(f"Modelo: {_modelo(web)}")
    anotar(f"Desfase de su reloj con este PC: {round((reloj - datetime.now()).total_seconds())} s")
    # Con margen a ambos lados: revela si el equipo responde en hora local o UTC.
    canal, tramos = 0, []
    for canal in range(1, min(d.canales, 4) + 1):
        crudos = buscar(web, canal, reloj - timedelta(days=1), reloj + timedelta(days=1))
        tramos = unir(crudos, datetime.min, datetime.max)
        anotar(f"Canal {canal}: {len(crudos)} archivos, {len(tramos)} tramos")
        if tramos:
            break
    if not tramos:
        anotar("Sin grabaciones en las últimas 24 horas")
        return
    ultimo = tramos[-1]
    anotar(f"Último tramo: de {ultimo.inicio} a {ultimo.fin}")
    anotar(f"Final respecto a la hora local del equipo: {round((ultimo.fin - reloj).total_seconds())} s")
    if utc:
        anotar(f"Final respecto a la hora UTC: {round((ultimo.fin - utc).total_seconds())} s")
    hoy = buscar_dia(web, canal, reloj.date())
    anotar(f"Búsqueda del día de hoy: {len(hoy)} tramos")

    momento = max(ultimo.inicio, ultimo.fin - timedelta(minutes=10))
    rep = Reproductor(Fuente([], d.transporte, hilos=4), acceso,
                      lambda a, b: d.url_grabacion(canal, clave, a, b), tramos, momento)
    rep.objetivo = (640, 360)
    t0 = time.monotonic()
    rep.start()
    while rep.is_alive() and rep.estado != EN_VIVO and time.monotonic() - t0 < 30:
        time.sleep(0.05)
    if rep.estado == EN_VIVO:
        anotar(f"Reproducción: primera imagen en {time.monotonic() - t0:.1f} s")
        p0, t0 = rep.posicion, time.monotonic()
        rep.join(8)
        avance = (rep.posicion - p0).total_seconds()
        imagen = rep.captura()
        tam = f"{imagen.shape[1]}x{imagen.shape[0]}" if imagen is not None else "sin imagen"
        anotar(f"Avanzó {avance:.1f} s de vídeo en {time.monotonic() - t0:.1f} s, {tam}")
    else:
        anotar(f"Reproducción: sin imagen. {rep.estado}: {rep.detalle}")
    rep.detener()
    rep.join(12)

    _probar_eventos(web, canal, reloj, anotar)
    _probar_velocidad(d, clave, canal, momento, anotar)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as carpeta:
        t0 = time.monotonic()
        e = Exportador(Fuente([], d.transporte), acceso, lambda a, b: d.url_grabacion(canal, clave, a, b),
                       tramos, momento, momento + timedelta(seconds=20), carpeta, "prueba",
                       ESCALA_EXPORTAR if d.marca == "hikvision" else 1)
        e.start()
        e.join(90)
        tardo = time.monotonic() - t0
        if e.is_alive():
            e.detener()
            e.join(12)
        if e.archivos:
            anotar(f"Exportación de 20 s a x{e.escala}: {e.segundos:.1f} s guardados en {tardo:.1f} s, {e.formato}"
                   f"{', ' + e.detalle if e.detalle else ''}")
        else:
            anotar(f"Exportación: sin archivo. {e.detalle or 'el equipo no envió vídeo'}")


def _probar_eventos(web: Web, canal: int, reloj: datetime, anotar) -> None:
    """¿Dónde guarda el equipo el movimiento? Se prueban varias formas de preguntarlo."""
    if web.disp.marca == "dahua":
        for evento in ("VideoMotion", "AllEvent"):
            try:
                crudos = buscar(web, canal, reloj - timedelta(days=1), reloj, evento)
                anotar(f"Búsqueda de eventos {evento}: {len(crudos)} archivos")
            except Fallo as e:
                anotar(f"Búsqueda de eventos {evento}: {e}")
        return
    desde, hasta = reloj - timedelta(days=1), reloj
    for descriptor in ("//recordType.meta.std-cgi.com", "//recordType.meta.std-cgi.com/AllEvent",
                       "//recordType.meta.std-cgi.com/MOTION", "//recordType.meta.std-cgi.com/motion",
                       "//recordType.meta.hikvision.com/MOTION", "//metadata.ISAPI.org/VideoMotion"):
        cuerpo = ('<?xml version="1.0" encoding="utf-8"?><CMSearchDescription>'
                  f"<searchID>{str(uuid.uuid4()).upper()}</searchID><trackList><trackID>{canal}01</trackID>"
                  f"</trackList><timeSpanList><timeSpan><startTime>{desde:%Y-%m-%dT%H:%M:%SZ}</startTime>"
                  f"<endTime>{hasta:%Y-%m-%dT%H:%M:%SZ}</endTime></timeSpan></timeSpanList>"
                  "<maxResults>40</maxResults><searchResultPostion>0</searchResultPostion><metadataList>"
                  f"<metadataDescriptor>{descriptor}</metadataDescriptor></metadataList></CMSearchDescription>")
        try:
            r = leer_xml(web.pedir("POST", "/ISAPI/ContentMgmt/search", cuerpo))
            tipos = Counter(_ultimo(x.findtext(".//metadataDescriptor")) for x in r.findall(".//searchMatchItem"))
            anotar(f"Búsqueda {descriptor}: {sum(tipos.values())} archivos; tipos: "
                   f"{', '.join(f'{k} {n}' for k, n in tipos.items()) or 'ninguno'}")
        except Fallo as e:
            anotar(f"Búsqueda {descriptor}: {e}")
    # Registro de eventos: existe aunque la grabación sea continua.
    for meta in ("log.std-cgi.com/Alarm",):
        cuerpo = ('<?xml version="1.0" encoding="utf-8"?><CMSearchDescription>'
                  f"<searchID>{str(uuid.uuid4()).upper()}</searchID><metaId>{meta}</metaId>"
                  f"<timeSpanList><timeSpan><startTime>{desde:%Y-%m-%dT%H:%M:%SZ}</startTime>"
                  f"<endTime>{hasta:%Y-%m-%dT%H:%M:%SZ}</endTime></timeSpan></timeSpanList>"
                  "<maxResults>40</maxResults><searchResultPostion>0</searchResultPostion></CMSearchDescription>")
        try:
            r = leer_xml(web.pedir("POST", "/ISAPI/ContentMgmt/logSearch", cuerpo))
            items = r.findall(".//searchMatchItem") or r.findall(".//matchElement")
            anotar(f"Registro {meta}: {len(items)} entradas ({r.findtext('responseStatusStrg') or '?'})")
            # Sin IP ni usuario: solo cómo se escribe cada campo, con los números de canal agrupados.
            for campo in ("metaId", "logDescriptor", "paraType"):
                valores = Counter(_anonimo(x.findtext(f".//{campo}")) for x in items)
                anotar(f"  {campo}: {'; '.join(f'{k} ({n})' for k, n in valores.most_common(8)) or 'vacío'}")
            if items:
                anotar(f"  StartDateTime: {_anonimo(items[0].findtext('.//StartDateTime'))} "
                       f"… {_anonimo(items[-1].findtext('.//StartDateTime'))}")
        except Fallo as e:
            anotar(f"Registro {meta}: {e}")


def _anonimo(texto: str | None) -> str:
    texto = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}\b", "<ip>", (texto or "").strip())
    return re.sub(r"[\w.%+-]+@[\w.-]+", "<correo>", texto)[:120] or "-"


def _ultimo(texto: str | None) -> str:
    """Último tramo de un identificador como «recordType.meta.std-cgi.com/CMR»."""
    return (texto or "?").strip().rpartition("/")[2] or "?"


def _probar_velocidad(d: Dispositivo, clave: str, canal: int, momento: datetime, anotar) -> None:
    """¿A qué ritmo envía el equipo si se lee sin frenar, y si se le pide más velocidad?"""
    for nombre, cabeceras in (("normal", ""), ("Scale 4", "Scale: 4.0"), ("Rate-Control no", "Rate-Control: no"),
                              ("Scale 4 y Rate-Control no", "Scale: 4.0\r\nRate-Control: no")):
        time.sleep(1)
        url = d.url_grabacion(canal, clave, momento, momento + timedelta(minutes=10))
        opciones = {"rtsp_transport": d.transporte, "allowed_media_types": "video",
                    "user_agent": "VisorCam" + (f"\r\n{cabeceras}" if cabeceras else "")}
        cont = None
        try:
            t0 = time.monotonic()
            cont = av.open(url, options=opciones, timeout=(10, 8))
            v = cont.streams.video[0]
            primera = marca = None
            paquetes = claves = 0
            for p in cont.demux(v):
                if p.size == 0:
                    break
                m = p.dts if p.dts is not None else p.pts
                if m is not None:
                    primera = m if primera is None else primera
                    marca = m
                paquetes += 1
                claves += p.is_keyframe
                if time.monotonic() - t0 > 8:
                    break
            tardo = time.monotonic() - t0
            video = float((marca - primera) * v.time_base) if marca is not None else 0.0
            anotar(f"Velocidad ({nombre}): {video:.1f} s de vídeo en {tardo:.1f} s (x{video / tardo:.1f}), "
                   f"{paquetes} imágenes, {claves} clave")
        except Exception as e:
            anotar(f"Velocidad ({nombre}): {clasificar(e)}")
        finally:
            if cont is not None:
                cont.close()


def _hora(web: Web) -> tuple[datetime, datetime | None]:
    """Hora de pared del equipo y, si informa su zona, la misma en UTC."""
    if web.disp.marca == "dahua":
        return leer_hora(web.pedir("GET", "/cgi-bin/global.cgi?action=getCurrentTime").partition("=")[2]), None
    texto = (leer_xml(web.pedir("GET", "/ISAPI/System/time")).findtext("localTime") or "").strip()
    local = leer_hora(texto)
    try:
        con_zona = datetime.fromisoformat(texto)
    except ValueError:
        return local, None
    return local, con_zona.astimezone(timezone.utc).replace(tzinfo=None) if con_zona.tzinfo else None


def _modelo(web: Web) -> str:
    try:
        if web.disp.marca == "dahua":
            m = re.search(r"type=(.*)", web.pedir("GET", "/cgi-bin/magicBox.cgi?action=getDeviceType"))
            return m[1].strip() if m else "desconocido"
        r = leer_xml(web.pedir("GET", "/ISAPI/System/deviceInfo"))
        return f"{r.findtext('model')} · firmware {r.findtext('firmwareVersion')}"
    except Exception as e:
        return f"desconocido ({clasificar(e)})"
