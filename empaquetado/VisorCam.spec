# Uso, desde la raíz del proyecto:  pyinstaller empaquetado/VisorCam.spec
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

a = Analysis(
    ["lanzador.py"],
    pathex=[".."],
    # keyring descubre los almacenes por metadatos: sin esto las contraseñas
    # acabarían sin cifrar en config.json.
    hiddenimports=collect_submodules("keyring.backends"),
    datas=copy_metadata("keyring"),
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
