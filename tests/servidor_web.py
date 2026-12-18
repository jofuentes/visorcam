"""API web mínima de un NVR Hikvision o Dahua para buscar grabaciones, con Digest."""

from __future__ import annotations

import hashlib
import re
import threading
import xml.etree.ElementTree as ET
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

F = "%Y-%m-%dT%H:%M:%SZ"


class ServidorWeb(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, usuario="admin", clave="cl@ve:1/ñ", archivos=(), pagina=40, estado=None):
        self.usuario, self.clave, self.archivos = usuario, clave, list(archivos)
        self.alarmas: list[tuple[datetime, str]] = []  # (hora, «motionStart/3»)
        self.tope_registro = 10**9  # como el NVR real: no da más entradas por búsqueda
        self.pagina, self.estado = pagina, estado
        self.rechazos, self.peticiones, self.buscadores = 0, [], {}
        super().__init__(("127.0.0.1", 0), _Peticion)
        self.puerto = self.server_address[1]
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def cerrar(self):
        self.shutdown()
        self.server_close()


def _md5(s):
    return hashlib.md5(s.encode()).hexdigest()


class _Peticion(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def responder(self, texto, estado=200, cab=()):
        datos = texto.encode()
        self.send_response(estado)
        for k, v in cab:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        self.atender("")

    def do_POST(self):
        self.atender(self.rfile.read(int(self.headers["Content-Length"])).decode())

    def atender(self, cuerpo):
        s = self.server
        cab = self.headers.get("Authorization", "").encode("latin-1").decode("utf-8")
        m = {k: a or b for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^\s,]+))', cab)}
        bien = _md5(f"{_md5(f'{s.usuario}:nvr:{s.clave}')}:n1:{m.get('nc')}:{m.get('cnonce')}:auth:"
                    f"{_md5(f'{self.command}:{self.path}')}")
        if m.get("response") != bien:
            s.rechazos += bool(m)
            self.responder("", 401, [("WWW-Authenticate", 'Basic realm="nvr"'),
                                     ("WWW-Authenticate", 'Digest qop="auth", realm="nvr", nonce="n1"')])
            return
        s.peticiones.append(self.path)
        if s.estado:
            self.responder("", s.estado)
        elif self.path == "/ISAPI/ContentMgmt/search":
            self.hikvision(ET.fromstring(cuerpo))
        elif self.path == "/ISAPI/ContentMgmt/logSearch":
            self.registro(ET.fromstring(cuerpo))
        elif self.path == "/ISAPI/System/time":
            self.responder(f"<Time xmlns='x'><localTime>{datetime.now():%Y-%m-%dT%H:%M:%S}-07:00</localTime></Time>")
        elif self.path == "/ISAPI/System/deviceInfo":
            self.responder("<DeviceInfo><model>SIM</model><firmwareVersion>V1</firmwareVersion></DeviceInfo>")
        elif self.path.startswith("/cgi-bin/mediaFileFind.cgi"):
            self.dahua({k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()})
        elif "getCurrentTime" in self.path:
            self.responder(f"result={datetime.now():%Y-%m-%d %H:%M:%S}\r\n")
        else:
            self.responder("", 404)

    def en_rango(self, canal, ini, fin, eventos=False):
        """Archivos (canal, inicio, fin[, "movimiento"]) del intervalo, sin la marca."""
        return [a[:3] for a in self.server.archivos
                if a[0] == canal and a[2] > ini and a[1] < fin and (not eventos or a[3:] == ("movimiento",))]

    def hikvision(self, x):
        ini, fin = (datetime.strptime(x.findtext(f".//{t}"), F) for t in ("startTime", "endTime"))
        eventos = x.findtext(".//metadataDescriptor").endswith(("/VideoMotion", "/AllEvent"))
        todos = self.en_rango(int(x.findtext(".//trackID")) // 100, ini, fin, eventos)
        pos = int(x.findtext("searchResultPostion"))
        parte = todos[pos : pos + self.server.pagina]
        estado = "NO MATCHES" if not todos else "MORE" if pos + len(parte) < len(todos) else "OK"
        items = "".join(f"<searchMatchItem><timeSpan><startTime>{a:{F}}</startTime><endTime>{b:{F}}</endTime>"
                        "</timeSpan></searchMatchItem>" for _, a, b in parte)
        self.responder('<?xml version="1.0"?><CMSearchResult xmlns="http://www.hikvision.com/ver20/XMLSchema">'
                       f"<responseStatusStrg>{estado}</responseStatusStrg><matchList>{items}</matchList></CMSearchResult>")

    def registro(self, x):
        ini, fin = (datetime.strptime(x.findtext(f".//{t}"), F) for t in ("startTime", "endTime"))
        todas = sorted(a for a in self.server.alarmas if ini <= a[0] <= fin)[: self.server.tope_registro]
        pos = int(x.findtext("searchResultPostion"))
        parte = todas[pos : pos + 40]
        estado = "NO MATCHES" if not todas else "MORE" if pos + len(parte) < len(todas) else "OK"
        items = "".join(f"<searchMatchItem><logDescriptor><metaId>log.hikvision.com/Alarm/{m}</metaId>"
                        f"<StartDateTime>{t:{F}}</StartDateTime><ipAddress>10.1.2.3</ipAddress>"
                        "<userName>admin</userName></logDescriptor></searchMatchItem>" for t, m in parte)
        self.responder(f"<CMSearchResult><responseStatusStrg>{estado}</responseStatusStrg>"
                       f"<matchList>{items}</matchList></CMSearchResult>")

    def dahua(self, q):
        b, f = self.server.buscadores, "%Y-%m-%d %H:%M:%S"
        if q["action"] == "factory.create":
            b["7"] = []
            self.responder("result=7\r\n")
        elif q["action"] == "findFile":
            ini, fin = (datetime.strptime(q[f"condition.{t}"], f) for t in ("StartTime", "EndTime"))
            b["7"] = self.en_rango(int(q["condition.Channel"]), ini, fin, q.get("condition.Flags[0]") == "Event")
            self.responder("OK\r\n" if b["7"] else "Error\r\n", 200 if b["7"] else 400)
        elif q["action"] == "findNextFile":
            n = int(q["count"])
            parte, b["7"] = b["7"][:n], b["7"][n:]
            self.responder(f"found={len(parte)}\r\n" + "".join(
                f"items[{i}].StartTime={x:{f}}\r\nitems[{i}].EndTime={y:{f}}\r\nitems[{i}].VideoStream=Main\r\n"
                for i, (_, x, y) in enumerate(parte)))
        elif q["action"] == "destroy":
            b.pop("7")
            self.responder("OK")
        else:
            self.responder("OK")
