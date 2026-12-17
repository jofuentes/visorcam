import gc
import os
import sys
import time
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class EnMemoria(KeyringBackend):
    """Las pruebas nunca tocan el almacén de contraseñas real."""

    priority = 1

    def __init__(self):
        super().__init__()
        self.d = {}

    def get_password(self, s, u):
        return self.d.get((s, u))

    def set_password(self, s, u, p):
        self.d[s, u] = p

    def delete_password(self, s, u):
        del self.d[s, u]


@pytest.fixture(autouse=True)
def almacen():
    keyring.set_keyring(EnMemoria())


@pytest.fixture(autouse=True)
def recolector():
    """Como en el visor: las ventanas de cada prueba se destruyen en este hilo."""
    gc.disable()
    yield
    gc.collect()


@pytest.fixture
def servidor():
    from servidor_rtsp import Servidor

    creados = []

    def crear(**kw):
        creados.append(Servidor(**kw))
        return creados[-1]

    yield crear
    for s in creados:
        s.cerrar()


@pytest.fixture
def web():
    from servidor_web import ServidorWeb

    creados = []

    def crear(**kw):
        creados.append(ServidorWeb(**kw))
        return creados[-1]

    yield crear
    for s in creados:
        s.cerrar()


def esperar(cond, segundos=15, paso=lambda: time.sleep(0.02)):
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        if cond():
            return True
        paso()
    return False
