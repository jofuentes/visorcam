"""Dispositivos, disposiciones de mosaico y configuración en disco."""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

SERVICIO = "VisorCam"
MARCAS = {"hikvision": "Hikvision", "dahua": "Dahua", "generico": "Otra (URL RTSP)"}


# ------------------------------------------------------------- dispositivos
@dataclass
class Dispositivo:
    nombre: str
    marca: str = "hikvision"
    host: str = ""
    puerto: int = 554
    puerto_web: int = 80  # para buscar grabaciones; 443 y 8443 usan HTTPS
    usuario: str = "admin"
    canales: int = 1
    transporte: str = "tcp"
    # Solo para la marca "generico": URLs sin credenciales.
    url_principal: str = ""
    url_secundaria: str = ""
    nombres: dict[str, str] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def nombre_canal(self, canal: int) -> str:
        propio = self.nombres.get(str(canal))
        if propio:
            return propio
        return self.nombre if self.canales == 1 else f"{self.nombre} · Canal {canal}"

    def url(self, canal: int, principal: bool, clave: str) -> str:
        cred = self._credenciales(clave)
        if self.marca == "generico":
            base = self.url_principal if principal else (self.url_secundaria or self.url_principal)
            p = urlsplit(base.strip())
            return urlunsplit((p.scheme, cred + p.netloc.rpartition("@")[2], p.path, p.query, ""))
        raiz = f"rtsp://{cred}{self._host_url()}:{self.puerto}"
        if self.marca == "dahua":
            return f"{raiz}/cam/realmonitor?channel={canal}&subtype={0 if principal else 1}"
        return f"{raiz}/Streaming/Channels/{canal}{'01' if principal else '02'}"

    def url_grabacion(self, canal: int, clave: str, inicio: datetime, fin: datetime) -> str:
        """Reproducción de lo grabado en el equipo, en la hora local del equipo."""
        raiz = f"rtsp://{self._credenciales(clave)}{self._host_url()}:{self.puerto}"
        if self.marca == "dahua":
            f = "%Y_%m_%d_%H_%M_%S"
            return (f"{raiz}/cam/playback?channel={canal}&subtype=0"
                    f"&starttime={inicio:{f}}&endtime={fin:{f}}")
        # Pese a la "Z", los NVR Hikvision suelen usar aquí su hora local.
        f = "%Y%m%dT%H%M%SZ"
        return f"{raiz}/Streaming/tracks/{canal}01?starttime={inicio:{f}}&endtime={fin:{f}}"

    @property
    def tiene_grabaciones(self) -> bool:
        return self.marca in ("hikvision", "dahua")

    def _credenciales(self, clave: str) -> str:
        if not self.usuario:
            return ""
        return f"{quote(self.usuario, safe='')}:{quote(clave, safe='')}@"

    def _host_url(self) -> str:
        return f"[{self.host}]" if ":" in self.host else self.host


def clave_camara(dispositivo_id: str, canal: int) -> str:
    return f"{dispositivo_id}/{canal}"


# ------------------------------------------------------------ disposiciones
Celda = tuple[int, int, int, int]  # fila, columna, alto, ancho
MAX_LADO = 8
PREDEFINIDAS = ["1x1", "2x2", "3x3", "4x4", "5x5", "6x6", "1+5", "1+7", "2+8"]
_GRANDES: dict[str, tuple[int, int, list[Celda]]] = {
    "1+5": (3, 3, [(0, 0, 2, 2)]),
    "1+7": (4, 4, [(0, 0, 3, 3)]),
    "2+8": (4, 4, [(0, 0, 2, 2), (0, 2, 2, 2)]),
}


def disposicion(nombre: str) -> tuple[int, int, list[Celda]]:
    """Devuelve (filas, columnas, celdas). Acepta "FxC" o una con celdas grandes."""
    if nombre in _GRANDES:
        filas, cols, grandes = _GRANDES[nombre]
        ocupadas = {(f + i, c + j) for f, c, a, b in grandes for i in range(a) for j in range(b)}
        resto = [(f, c, 1, 1) for f in range(filas) for c in range(cols) if (f, c) not in ocupadas]
        return filas, cols, grandes + resto
    m = re.fullmatch(r"(\d+)x(\d+)", nombre)
    if not m or not all(1 <= int(x) <= MAX_LADO for x in m.groups()):
        raise ValueError(f"Disposición no válida: {nombre}")
    filas, cols = map(int, m.groups())
    return filas, cols, [(f, c, 1, 1) for f in range(filas) for c in range(cols)]


def disposicion_para(n: int) -> str:
    """La cuadrícula más pequeña en la que caben n cámaras."""
    for lado in range(1, MAX_LADO + 1):
        if lado * lado >= n:
            return f"{lado}x{lado}"
    return f"{MAX_LADO}x{MAX_LADO}"


# ------------------------------------------------------------ configuración
def carpeta_config() -> Path:
    if os.environ.get("VISORCAM_DIR"):
        return Path(os.environ["VISORCAM_DIR"])
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "VisorCam"


AJUSTES = {
    "carpeta": str(Path.home() / "VisorCam"),
    "estirar": False,
    "info": False,
    "gpu": False,
}


class Config:
    def __init__(self, ruta: Path | None = None):
        self.ruta = ruta or carpeta_config() / "config.json"
        self.dispositivos: dict[str, Dispositivo] = {}
        self.vistas: dict[str, dict] = {}
        self.ultima: dict = {}
        self.ajustes = dict(AJUSTES)
        self._claves_archivo: dict[str, str] = {}
        self._claves_cache: dict[str, str] = {}
        self._cargar()

    def _cargar(self) -> None:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except ValueError:
            # No machacar un archivo dañado: se aparta para poder recuperarlo.
            self.ruta.replace(self.ruta.with_suffix(".roto.json"))
            return
        validos = {f.name for f in fields(Dispositivo)}
        for d in datos.get("dispositivos", []):
            disp = Dispositivo(**{k: v for k, v in d.items() if k in validos})
            self.dispositivos[disp.id] = disp
        self.vistas = datos.get("vistas", {})
        self.ultima = datos.get("ultima", {})
        self.ajustes.update(datos.get("ajustes", {}))
        self._claves_archivo = datos.get("claves", {})

    def guardar(self) -> None:
        datos = {
            "version": 1,
            "dispositivos": [asdict(d) for d in self.dispositivos.values()],
            "vistas": self.vistas,
            "ultima": self.ultima,
            "ajustes": self.ajustes,
        }
        if self._claves_archivo:
            datos["claves"] = self._claves_archivo
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_suffix(".tmp")
        # 0600: puede contener contraseñas si no hay almacén del sistema.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.ruta)

    # -- contraseñas: almacén del sistema; si no existe, config.json
    def clave(self, disp_id: str) -> str:
        if disp_id in self._claves_cache:
            return self._claves_cache[disp_id]
        valor = self._claves_archivo.get(disp_id)
        if valor is None:
            try:
                import keyring

                valor = keyring.get_password(SERVICIO, disp_id)
            except Exception:
                valor = None
        self._claves_cache[disp_id] = valor or ""
        return valor or ""

    def poner_clave(self, disp_id: str, clave: str) -> bool:
        """Guarda la contraseña. False si tuvo que quedar en texto plano."""
        self._claves_cache[disp_id] = clave
        try:
            import keyring

            keyring.set_password(SERVICIO, disp_id, clave)
            if keyring.get_password(SERVICIO, disp_id) == clave:
                self._claves_archivo.pop(disp_id, None)
                return True
        except Exception:
            pass
        self._claves_archivo[disp_id] = clave
        return False

    def borrar_dispositivo(self, disp_id: str) -> None:
        self.dispositivos.pop(disp_id, None)
        self._claves_archivo.pop(disp_id, None)
        self._claves_cache.pop(disp_id, None)
        try:
            import keyring

            keyring.delete_password(SERVICIO, disp_id)
        except Exception:
            pass
        for vista in [*self.vistas.values(), self.ultima]:
            vista["celdas"] = [
                None if c and c.split("/")[0] == disp_id else c for c in vista.get("celdas", [])
            ]

    # -- cámaras
    def camara(self, clave: str | None) -> tuple[Dispositivo, int] | None:
        if not clave or "/" not in clave:
            return None
        disp_id, _, canal = clave.partition("/")
        disp = self.dispositivos.get(disp_id)
        if not disp or not canal.isdigit() or not 1 <= int(canal) <= disp.canales:
            return None
        return disp, int(canal)

    def nombre_camara(self, clave: str) -> str:
        cam = self.camara(clave)
        return cam[0].nombre_canal(cam[1]) if cam else "Cámara eliminada"
