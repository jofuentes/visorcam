"""Motor de vídeo: un hilo por stream. No depende de Qt.

La interfaz consulta `tomar_imagen()` con un temporizador; los hilos nunca
tocan widgets. Si la interfaz no ha recogido la última imagen, el hilo sigue
decodificando pero no convierte más, así que un equipo lento pierde fluidez
en lugar de acumular retraso.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import av
import av.error
import numpy as np

CONECTANDO, EN_VIVO, REINTENTANDO, RECHAZADO, DETENIDO = (
    "conectando", "en_vivo", "reintentando", "rechazado", "detenido",
)
ESPERA_APERTURA = 10.0
ESPERA_LECTURA = 8.0
ESPERA_MAX = 15.0


class Acceso:
    """Estado de acceso compartido por todos los streams de un dispositivo.

    Hikvision y Dahua bloquean la IP tras varios intentos con mala contraseña.
    Con un mosaico de 16 canales bastaría abrirlo una vez. Por eso el primer
    stream valida las credenciales en solitario y, si se rechazan, ningún otro
    lo intenta hasta que el usuario pulse Reconectar o edite el dispositivo.
    """

    def __init__(self) -> None:
        self.turno = threading.Lock()
        self.verificado = False
        self.rechazado = False
        # El directo funciona, pero no se aceptó la búsqueda o la reproducción.
        self.sin_grabaciones = False
        self.fallo_red: tuple[float, str] | None = None


@dataclass
class Fuente:
    urls: list[str]  # en orden de preferencia
    transporte: str = "tcp"
    gpu: bool = False
    hilos: int = 1
    cabeceras: str = ""  # RTSP extra, p. ej. «Scale: 4.0» para reproducir más rápido
    lectura: float | None = None  # segundos sin datos que se toleran; None: ESPERA_LECTURA


class Fallo(Exception):
    def __init__(self, tipo: str, mensaje: str):
        super().__init__(mensaje)
        self.tipo = tipo  # "auth", "red", "canal", "datos" o "fatal"


class _Detenido(Exception):
    pass


def clasificar(e: Exception) -> Fallo:
    """Traduce errores de FFmpeg. Nunca incluye la URL: lleva la contraseña."""
    if isinstance(e, Fallo):
        return e
    if isinstance(e, (av.error.HTTPUnauthorizedError, av.error.HTTPForbiddenError)):
        return Fallo("auth", "Usuario o contraseña rechazados")
    if isinstance(e, av.error.HTTPNotFoundError):
        return Fallo("canal", "El canal no existe en el dispositivo")
    if isinstance(e, av.error.HTTPError):
        return Fallo("canal", "El dispositivo rechazó el stream (¿demasiadas conexiones?)")
    if isinstance(e, ConnectionRefusedError):
        return Fallo("red", "Conexión rechazada: revisa el puerto RTSP")
    if isinstance(e, (TimeoutError, av.error.ExitError)):
        return Fallo("red", "El dispositivo no responde")
    if isinstance(e, (OSError, EOFError)):
        return Fallo("red", "Sin conexión con el dispositivo")
    return Fallo("datos", "El stream no contiene vídeo válido")


def _hwaccel():
    from av.codec.hwaccel import HWAccel

    tipo = {"win32": "d3d11va", "darwin": "videotoolbox"}.get(sys.platform, "vaapi")
    return HWAccel(device_type=tipo, allow_software_fallback=True)


def abrir(url: str, transporte: str = "tcp", gpu: bool = False, inmediato: bool = True,
          cabeceras: str = "", lectura: float | None = None):
    opciones = {
        "rtsp_transport": transporte,
        "allowed_media_types": "video",
        # Medio segundo de análisis basta para ver; al grabar hacen falta las cabeceras.
        "analyzeduration": "500000" if inmediato else "2000000",
        "max_delay": "500000",
    }
    if inmediato:
        opciones["fflags"] = "nobuffer"
    if cabeceras:
        # FFmpeg no permite añadir cabeceras RTSP; las del agente se envían en cada petición.
        opciones["user_agent"] = "VisorCam\r\n" + cabeceras
    extra = {}
    if gpu:
        try:
            extra["hwaccel"] = _hwaccel()
        except Exception:
            pass
    try:
        cont = av.open(url, options=opciones, timeout=(ESPERA_APERTURA, lectura or ESPERA_LECTURA), **extra)
    except Exception as e:
        # Se repite sin GPU solo si el problema no es de red ni de acceso.
        if extra and clasificar(e).tipo == "datos":
            return abrir(url, transporte, False, inmediato, cabeceras, lectura)
        raise
    if not cont.streams.video:
        cont.close()
        raise Fallo("canal", "El stream no contiene vídeo")
    return cont


class _Hilo(threading.Thread):
    """Conexión con reintentos, común a ver y grabar."""

    inmediato = True

    def __init__(self, fuente: Fuente, acceso: Acceso, nombre: str):
        super().__init__(name=nombre, daemon=True)
        self.fuente = fuente
        self.acceso = acceso
        self.estado = CONECTANDO
        self.detalle = ""
        self.indice_url = 0
        self._fin = threading.Event()

    def detener(self) -> None:
        self._fin.set()

    def run(self) -> None:
        espera, fallidos = 1.0, 0
        while not self._fin.is_set():
            cont = None
            hubo_video = False
            try:
                cont = self._conectar()
                for _ in self._procesar(cont):
                    hubo_video = True
                    if self._fin.is_set():
                        break
                else:
                    raise Fallo("red", "El dispositivo cerró la conexión")
            except _Detenido:
                break
            except Exception as e:
                if self._fin.is_set():
                    break
                fallo = clasificar(e)
                self.detalle = str(fallo)
                if fallo.tipo == "auth":
                    self.estado = RECHAZADO
                    return
                if fallo.tipo == "fatal":
                    self.estado = DETENIDO
                    return
                fallidos = 0 if hubo_video else fallidos + 1
                if fallo.tipo == "canal" or (fallo.tipo == "datos" and fallidos > 1):
                    # P. ej. substream desactivado en la cámara: usar el principal.
                    self.indice_url = (self.indice_url + 1) % len(self.fuente.urls)
                self.estado = REINTENTANDO
            finally:
                self._limpiar()
                if cont is not None:
                    try:
                        cont.close()
                    except Exception:
                        pass
            espera = 1.0 if hubo_video else min(espera * 2, ESPERA_MAX)
            self._fin.wait(espera)
        self.estado = DETENIDO

    def _conectar(self):
        a = self.acceso
        f = self.fuente
        url = f.urls[self.indice_url]
        if a.verificado:
            return abrir(url, f.transporte, f.gpu, self.inmediato, f.cabeceras, f.lectura)
        while not a.turno.acquire(timeout=0.2):
            if self._fin.is_set():
                raise _Detenido
        try:
            if self._fin.is_set():
                raise _Detenido
            if a.rechazado:
                raise Fallo("auth", "Usuario o contraseña rechazados")
            if a.fallo_red and time.monotonic() - a.fallo_red[0] < 3:
                raise Fallo("red", a.fallo_red[1])
            # Otro stream pudo validar el acceso mientras este esperaba su turno.
            if not a.verificado:
                try:
                    cont = abrir(url, f.transporte, f.gpu, self.inmediato, f.cabeceras, f.lectura)
                except Exception as e:
                    fallo = clasificar(e)
                    if fallo.tipo == "auth":
                        a.rechazado = True
                    elif fallo.tipo == "red":
                        a.fallo_red = (time.monotonic(), str(fallo))
                    elif isinstance(e, av.error.HTTPNotFoundError):
                        a.verificado = True  # respondió 404: ya pasó el 401
                    raise fallo from None
                a.verificado = True
                return cont
        finally:
            a.turno.release()
        # Ya sin el turno: el resto del mosaico abre a la vez, no en fila.
        return abrir(url, f.transporte, f.gpu, self.inmediato, f.cabeceras, f.lectura)

    def _procesar(self, cont):
        raise NotImplementedError

    def _limpiar(self) -> None:
        pass


class Flujo(_Hilo):
    """Decodifica un stream y ofrece la última imagen al tamaño pedido."""

    def __init__(self, fuente: Fuente, acceso: Acceso):
        super().__init__(fuente, acceso, "flujo")
        self.objetivo: tuple[int, int] | None = None  # None: nadie lo mira
        self.info = ""
        self.fps = 0.0
        self.proporcion = 0.0  # ancho/alto real; hay substreams de píxel no cuadrado
        self._cerrojo = threading.Lock()
        self._imagen = None
        self._frame = None

    @property
    def hay_imagen(self) -> bool:
        return self._imagen is not None

    def tomar_imagen(self):
        """Imagen BGRA pendiente (ndarray alto×ancho×4) o None."""
        with self._cerrojo:
            img, self._imagen = self._imagen, None
            return img

    def captura(self):
        """Último fotograma a resolución completa en RGB, o None."""
        with self._cerrojo:
            frame = self._frame
            return None if frame is None else np.ascontiguousarray(frame.to_ndarray(format="rgb24"))

    def _preparar(self, cont):
        video = cont.streams.video[0]
        ctx = video.codec_context
        ctx.thread_type = "AUTO" if self.fuente.hilos != 1 else "SLICE"
        ctx.thread_count = self.fuente.hilos
        sar = float(ctx.sample_aspect_ratio or 1)
        self.proporcion = ctx.width * sar / ctx.height if ctx.width and ctx.height else 0.0
        return video, ctx

    def _procesar(self, cont):
        video, ctx = self._preparar(cont)
        errores, n, t0 = 0, 0, time.monotonic()
        for paquete in cont.demux(video):
            if paquete.size == 0:
                return
            try:
                frames = paquete.decode()
                errores = 0
            except av.error.InvalidDataError:
                errores += 1  # un paquete corrupto suelto es normal en red
                if errores > 100:
                    raise
                frames = []
            for frame in frames:
                n += 1
                self._publicar(frame)
            ahora = time.monotonic()
            if ahora - t0 >= 2:
                self.fps, n, t0 = n / (ahora - t0), 0, ahora
                self.info = f"{ctx.width}×{ctx.height}  {ctx.name.upper()}  {self.fps:.0f} fps"
            yield

    def _publicar(self, frame) -> None:
        with self._cerrojo:
            self._frame = frame
            if self.objetivo and self._imagen is None:
                ancho, alto = _encajar(frame.width, frame.height, *self.objetivo)
                img = frame.to_ndarray(
                    format="bgra", width=ancho, height=alto, interpolation="FAST_BILINEAR"
                )
                # PyAV puede devolver filas con relleno, que QImage no acepta.
                self._imagen = np.ascontiguousarray(img)
        if self.proporcion <= 0:
            self.proporcion = frame.width / frame.height
        self.estado = EN_VIVO
        self.detalle = ""

    def _limpiar(self) -> None:
        with self._cerrojo:
            self._frame = None


def _encajar(w: int, h: int, max_w: int, max_h: int) -> tuple[int, int]:
    """Reduce al hueco conservando proporción. Nunca amplía: eso lo hace Qt."""
    escala = min(1.0, max_w / w, max_h / h)
    return max(2, round(w * escala / 2) * 2), max(2, round(h * escala / 2) * 2)


class Grabador(_Hilo):
    """Guarda el stream en MKV sin recomprimir, con conexión propia.

    Al ser independiente del mosaico, cambiar de vista no corta la grabación.
    Tras un corte de red sigue en un archivo nuevo.
    """

    inmediato = False

    def __init__(self, fuente: Fuente, acceso: Acceso, carpeta: Path, nombre: str):
        super().__init__(fuente, acceso, "grabador")
        self.carpeta = Path(carpeta)
        self.nombre_archivo = nombre_seguro(nombre)
        self.archivos: list[Path] = []
        self._salida = None

    def _procesar(self, cont):
        entrada = cont.streams.video[0]
        destino = None
        inicio, ultimo = 0, -1
        for p in cont.demux(entrada):
            if p.size == 0:
                return
            if destino is None:
                if not p.is_keyframe or p.pts is None:
                    yield
                    continue
                destino = self._crear(entrada)
                inicio = p.pts if p.dts is None else min(p.pts, p.dts)
            # Marcas desde cero y siempre crecientes: muchas cámaras dan saltos.
            dts = p.dts if p.dts is not None else p.pts
            dts = ultimo + 1 if dts is None else max(dts - inicio, ultimo + 1)
            p.pts = dts if p.pts is None else max(dts, p.pts - inicio)
            p.dts = ultimo = dts
            p.stream = destino
            try:
                self._salida.mux(p)
            except Exception:
                raise Fallo("fatal", "No se pudo escribir la grabación (¿disco lleno?)") from None
            self.estado = EN_VIVO
            self.detalle = ""
            yield

    def _crear(self, entrada):
        try:
            self.carpeta.mkdir(parents=True, exist_ok=True)
            ruta = ruta_libre(self.carpeta, self.nombre_archivo, "mkv")
            self._salida = av.open(str(ruta), "w", format="matroska")
            destino = self._salida.add_stream_from_template(entrada)
        except Exception:
            raise Fallo("fatal", "No se pudo crear el archivo de grabación") from None
        self.archivos.append(ruta)
        return destino

    def _limpiar(self) -> None:
        if self._salida is not None:
            try:
                self._salida.close()
            except Exception:
                pass
            self._salida = None


def nombre_seguro(texto: str) -> str:
    limpio = "".join(c if c.isalnum() or c in " -_" else "_" for c in texto).strip()
    return limpio[:80] or "camara"


def ruta_libre(carpeta: Path, nombre: str, ext: str, momento: datetime | None = None) -> Path:
    base = f"{nombre}_{momento or datetime.now():%Y-%m-%d_%H-%M-%S}"
    ruta, n = carpeta / f"{base}.{ext}", 2
    while ruta.exists():
        ruta, n = carpeta / f"{base}_{n}.{ext}", n + 1
    return ruta


def probar(url: str, transporte: str) -> tuple[bool, str]:
    """Una sola conexión de prueba. Devuelve (correcto, mensaje)."""
    cont = None
    try:
        cont = abrir(url, transporte)
        c = cont.streams.video[0].codec_context
        return True, f"Conexión correcta: {c.width}×{c.height} {c.name.upper()}"
    except Exception as e:
        return False, str(clasificar(e))
    finally:
        if cont is not None:
            cont.close()
