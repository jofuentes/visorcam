# Uso, desde la raíz del proyecto:  pyinstaller empaquetado/VisorCam.spec
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

a = Analysis(
    ["lanzador.py"],
    pathex=[".."],
    # keyring descubre los almacenes por metadatos: sin esto las contraseñas
    # acabarían sin cifrar en config.json.
    hiddenimports=collect_submodules("keyring.backends"),
    # Licencias dentro del ejecutable, junto al código que las necesita.
    datas=copy_metadata("keyring") + [("../LICENSE", "."), ("../AVISOS-TERCEROS.md", "."),
                                      ("../licencias/LGPL-3.0.txt", "licencias")],
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas,
    name="VisorCam",
    icon="visorcam.ico",
    console=False,
    upx=False,
)
