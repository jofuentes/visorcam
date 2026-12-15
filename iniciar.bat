@echo off
rem Instala lo necesario la primera vez y abre VisorCam.
setlocal
cd /d "%~dp0"
if exist ".venv\listo" goto abrir
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info[:2] < (3, 12))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info[:2] < (3, 12))" >nul 2>&1 && set "PY=python"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY (
  echo Falta Python 3.12 o superior: https://www.python.org/downloads/
  pause
  exit /b 1
)
echo Preparando VisorCam por primera vez...
%PY% -m venv .venv || goto error
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto error
echo ok> ".venv\listo"
:abrir
start "" ".venv\Scripts\pythonw.exe" -m visorcam
exit /b 0
:error
echo.
echo No se pudo completar la instalacion. Si la ruta de esta carpeta es muy larga,
echo muevela a una mas corta, por ejemplo C:\VisorCam, borra .venv y repite.
pause
exit /b 1
