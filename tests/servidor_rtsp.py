"""Servidor RTSP mínimo para pruebas: Digest, H.264/H.265 por TCP intercalado.

Imita las rutas de Hikvision y Dahua con un vídeo generado.
    python tests/servidor_rtsp.py [puerto]
"""

from __future__ import annotations

import base64
import hashlib
import re
import socket
import socketserver
import struct
import sys
import threading
import time
from datetime import datetime

import av
import numpy as np

FPS = 15


def generar(ancho, alto, codec, tono=0):
    """Dos segundos de vídeo en bucle -> lista de fotogramas (lista de NAL)."""
    ctx = av.CodecContext.create({"h264": "libx264", "hevc": "libx265"}[codec], "w")
    ctx.width, ctx.height, ctx.pix_fmt = ancho, alto, "yuv420p"
    ctx.framerate, ctx.gop_size = FPS, FPS
    ctx.options = {"preset": "ultrafast", "tune": "zerolatency"}
    if codec == "hevc":
        ctx.options = {**ctx.options, "x265-params": "log-level=none:repeat-headers=1"}
    paquetes = []
    for i in range(FPS * 2):
        img = np.zeros((alto, ancho, 3), np.uint8)
        img[..., tono % 3] = np.linspace(30, 150, ancho, dtype=np.uint8)
        img[..., (tono + 1) % 3] = np.linspace(20, 90, alto, dtype=np.uint8)[:, None]
        x = int((ancho - alto // 5) * i / (FPS * 2))
        img[alto // 2 : alto // 2 + alto // 5, x : x + alto // 5] = 235
        paquetes += ctx.encode(av.VideoFrame.from_ndarray(img, format="rgb24"))
    paquetes += ctx.encode(None)
    return [[n for n in re.split(rb"\x00\x00\x00?\x01", bytes(p)) if n] for p in paquetes]


class Servidor(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, puerto=0, usuario="admin", clave="cl@ve:1/ñ", codec="h264", canales=16):
        self.usuario, self.clave, self.codec, self.canales = usuario, clave, codec, canales
        self.rechazos = 0
        self.conexiones: set[socket.socket] = set()
        self.rutas: list[str] = []
        self.sin_substream = False
        self.prisa = 1  # velocidad a la que envía las grabaciones
        self.calla_al_final = False  # al acabar deja de enviar sin cerrar
        self.acepta_scale = False  # si respeta la cabecera Scale de PLAY
        self.solo_claves = False  # con Scale, envía solo imágenes clave
        self.escalas: list[float] = []  # Scale pedida en cada PLAY
        self.demora: dict[int, float] = {}  # canal -> segundos que tarda en empezar, una vez
        self._videos = {}
        self._cerrojo = threading.Lock()
        super().__init__(("127.0.0.1", puerto), _Sesion)
        self.puerto = self.server_address[1]
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def video(self, canal, principal):
        with self._cerrojo:
            k = (canal % 3, principal)
            if k not in self._videos:
                tam = (1280, 720) if principal else (640, 360)
                self._videos[k] = generar(*tam, self.codec, canal)
            return self._videos[k]

    def cortar(self):
        for s in list(self.conexiones):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):
            super().handle_error(request, client_address)

    def cerrar(self):
        self.shutdown()
        self.cortar()
        self.server_close()


def _md5(s):
    return hashlib.md5(s.encode()).hexdigest()


class _Sesion(socketserver.StreamRequestHandler):
    def responder(self, cseq, estado="200 OK", cab=(), cuerpo=b""):
        lineas = [f"RTSP/1.0 {estado}", f"CSeq: {cseq}", *cab]
        if cuerpo:
            lineas.append(f"Content-Length: {len(cuerpo)}")
        self.wfile.write("\r\n".join(lineas).encode() + b"\r\n\r\n" + cuerpo)

    def autorizado(self, metodo, cab):
        m = dict(re.findall(r'(\w+)="([^"]*)"', cab.get("authorization", "")))
        if not m:
            return False
        s = self.server
        ha1 = _md5(f"{s.usuario}:cam:{s.clave}")
        ha2 = _md5(f"{metodo}:{m.get('uri', '')}")
        if m.get("username") == s.usuario and m.get("response") == _md5(f"{ha1}:abc123:{ha2}"):
            return True
        s.rechazos += 1
        return False

    def handle(self):
        self.server.conexiones.add(self.connection)
        try:
            self._atender()
        finally:
            self.server.conexiones.discard(self.connection)

    def _atender(self):
        video = None
        while linea := self.rfile.readline():
            metodo, url, _ = linea.decode().split(" ", 2)
            cab = {}
            while l := self.rfile.readline().decode().strip():
                k, _, v = l.partition(":")
                cab[k.lower()] = v.strip()
            cseq = cab.get("cseq", "0")
            if metodo == "OPTIONS":
                self.responder(cseq, cab=["Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN"])
                continue
            if not self.autorizado(metodo, cab):
                self.responder(cseq, "401 Unauthorized",
                               ['WWW-Authenticate: Digest realm="cam", nonce="abc123"'])
                continue
            if metodo == "DESCRIBE":
                self.server.rutas.append(url)
                cam = self.interpretar(url)
                if not cam:
                    self.responder(cseq, "404 Not Found")
                    continue
                video = self.server.video(*cam[:2])
                self.responder(cseq, cab=["Content-Type: application/sdp", f"Content-Base: {url}/"],
                               cuerpo=self.sdp(video))
            elif metodo == "SETUP":
                self.responder(cseq, cab=["Transport: RTP/AVP/TCP;unicast;interleaved=0-1", "Session: 1"])
            elif metodo == "PLAY":
                time.sleep(self.server.demora.pop(cam[0], 0))
                self.responder(cseq, cab=["Session: 1"])
                self.server.escalas.append(float(cab.get("scale", 1)))
                escala = self.server.escalas[-1] if self.server.acepta_scale else 1
                self.emitir(video, cam[2], escala)
                return
            else:
                self.responder(cseq)

    def interpretar(self, url):
        """(canal, principal, segundos que dura o None si es directo)."""
        if m := (re.search(r"/Streaming/tracks/(\d+)01\?starttime=(\w+)&endtime=(\w+)", url)
                 or re.search(r"/cam/playback\?channel=(\d+)&subtype=0&starttime=(\w+)&endtime=(\w+)", url)):
            f = "%Y%m%dT%H%M%SZ" if "Z" in m[2] else "%Y_%m_%d_%H_%M_%S"
            ini, fin = (datetime.strptime(x, f) for x in (m[2], m[3]))
            return int(m[1]), True, (fin - ini).total_seconds()
        if m := re.search(r"/Streaming/Channels/(\d+)0([12])", url):
            canal, principal = int(m[1]), m[2] == "1"
        elif m := re.search(r"/cam/realmonitor\?channel=(\d+)&subtype=([01])", url):
            canal, principal = int(m[1]), m[2] == "0"
        else:
            return None
        if canal > self.server.canales or (self.server.sin_substream and not principal):
            return None
        return canal, principal, None

    def sdp(self, video):
        def b64(n):
            return base64.b64encode(n).decode()

        if self.server.codec == "h264":
            ps = [n for n in video[0] if n[0] & 31 in (7, 8)]
            fmt = "H264/90000\r\na=fmtp:96 packetization-mode=1;sprop-parameter-sets=" + ",".join(map(b64, ps))
        else:
            t = {n[0] >> 1 & 63: b64(n) for n in video[0]}
            fmt = f"H265/90000\r\na=fmtp:96 sprop-vps={t[32]};sprop-sps={t[33]};sprop-pps={t[34]}"
        return (f"v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=cam\r\nt=0 0\r\nm=video 0 RTP/AVP 96\r\n"
                f"a=control:trackID=1\r\na=rtpmap:96 {fmt}\r\n").encode()

    def emitir(self, video, dura, escala=1):
        seq, i, t0 = 0, 0, time.monotonic()
        fps = FPS * self.server.prisa * escala if dura else FPS
        while dura is None or i < dura * FPS:
            if escala > 1 and self.server.solo_claves and i % FPS:
                i += 1
                continue
            ts = i * 90000 // FPS & 0xFFFFFFFF
            cargas = [c for nal in video[i % len(video)] for c in self.trocear(nal)]
            for j, c in enumerate(cargas):
                marca = 0x80 if j == len(cargas) - 1 else 0
                rtp = struct.pack("!BBHII", 0x80, 96 | marca, seq & 0xFFFF, ts, 7) + c
                self.wfile.write(struct.pack("!cBH", b"$", 0, len(rtp)) + rtp)
                seq += 1
            i += 1
            time.sleep(max(0, t0 + i / fps - time.monotonic()))

        if self.server.calla_al_final:
            self.connection.recv(1)

    def trocear(self, nal, mtu=1400):
        if len(nal) <= mtu:
            return [nal]
        if self.server.codec == "h264":
            pre, tipo, cuerpo = bytes([nal[0] & 0xE0 | 28]), nal[0] & 31, nal[1:]
        else:
            pre, tipo, cuerpo = bytes([nal[0] & 0x81 | 49 << 1, nal[1]]), nal[0] >> 1 & 63, nal[2:]
        partes = [cuerpo[k : k + mtu] for k in range(0, len(cuerpo), mtu)]
        ult = len(partes) - 1
        return [pre + bytes([(k == 0) << 7 | (k == ult) << 6 | tipo]) + p for k, p in enumerate(partes)]


if __name__ == "__main__":
    s = Servidor(int(sys.argv[1]) if len(sys.argv) > 1 else 8554, clave="prueba123")
    print(f"rtsp://127.0.0.1:{s.puerto}  usuario: admin  contraseña: prueba123", flush=True)
    threading.Event().wait()
