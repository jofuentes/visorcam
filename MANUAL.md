# Manual de instalación de VisorCam

[Windows](#windows) · [Linux](#linux) · [macOS](#macos) · [Primer uso](#primer-uso) ·
[Actualizar](#actualizar) · [Desinstalar](#desinstalar) · [Problemas frecuentes](#problemas-frecuentes)

| Sistema | Versión mínima | Qué se instala |
|---|---|---|
| Windows | 10 u 11 de 64 bits | Nada: se usa `VisorCam.exe` |
| Linux | Debian 13, Ubuntu 24.04, Fedora 40, Arch o equivalentes, de 64 bits y con escritorio | Python 3.12 o superior |
| macOS | 14 (Sonoma), Intel o Apple Silicon | Python 3.12 o superior |
| macOS 13 | Solo Intel | Python 3.12, 3.13 o 3.14 (3.15 no sirve) |

> **Estado:** probado con NVR reales en Windows 11, en Linux (Cutefish 1.0, basado en Debian 13,
> con Python 3.13, en Wayland y X11) y en macOS 13.7 (Intel). En otras versiones de macOS solo se
> comprobó que existen las dependencias. Los comandos de Fedora y Arch siguen la documentación de
> esas distribuciones, pero no se han probado en un equipo real. Pruébalo en un equipo antes de
> desplegarlo en varios.

El equipo debe llegar al puerto RTSP (normalmente TCP 554) de cada cámara o NVR.

## Obtener el código (Linux y macOS)

- **Desde la terminal:** `git clone https://github.com/jofuentes/visorcam.git ~/visorcam`
- **Desde el navegador:** abre <https://github.com/jofuentes/visorcam>, pulsa
  **Code › Download ZIP** y descomprímelo. El ZIP crea una carpeta llamada `visorcam-main`:
  cámbiale el nombre a `visorcam` y déjala en tu carpeta personal para seguir este manual tal cual.

## Windows

### Con el ejecutable (recomendado)

1. Descarga `VisorCam.exe` desde
   [Releases](https://github.com/jofuentes/visorcam/releases), en **Assets**.
2. Guárdalo en una carpeta fija, por ejemplo `C:\VisorCam`.
3. Ábrelo con doble clic. Tarda unos segundos en aparecer.
4. Si sale «Windows protegió su PC», pulsa **Más información › Ejecutar de todas formas**.
   Ocurre porque el programa no está firmado.

### Desde el código

1. Instala Python 3.12 o superior desde <https://www.python.org/downloads/>.
2. Copia el proyecto a una ruta corta, como `C:\VisorCam`.
3. Doble clic en `iniciar.bat`. La primera vez descarga unos 250 MB.

## Linux

Se instala igual en todas las distribuciones; solo cambia el comando del paso 1. Hace falta un
escritorio gráfico (X11 o Wayland) y unos 500 MB libres en disco.

### 1. Instalar los requisitos

**Debian, Ubuntu, Linux Mint, Pop!_OS y derivadas** (Debian 13, Ubuntu 24.04 o posteriores):

```sh
sudo apt update
sudo apt install git python3 python3-venv libxcb-cursor0 libegl1 libgl1
```

**Fedora** (40 o posterior):

```sh
sudo dnf install git python3 xcb-util-cursor mesa-libEGL mesa-libGL
```

**Arch Linux, Manjaro, EndeavourOS y derivadas:**

```sh
sudo pacman -Syu --needed git python xcb-util-cursor libglvnd
```

Comprueba que `python3 --version` muestre 3.12 o superior.

### 2. Descargar VisorCam

```sh
git clone https://github.com/jofuentes/visorcam.git ~/visorcam
```

### 3. Añadirlo al menú de aplicaciones

```sh
cd ~/visorcam
sh instalar-menu.sh
```

La primera vez descarga las dependencias, unos minutos según la conexión. Al terminar, VisorCam
aparece en el menú de aplicaciones como cualquier otro programa, con su icono. Ya no hace falta la
terminal para abrirlo.

Si mueves la carpeta, vuelve a ejecutar `sh instalar-menu.sh`. Para quitarlo del menú:
`sh instalar-menu.sh --quitar`.

Para abrirlo desde la terminal: `sh ~/visorcam/iniciar.sh`.

### Contraseñas

VisorCam guarda las contraseñas en el almacén del escritorio: GNOME Keyring o KWallet. GNOME,
KDE Plasma, Cinnamon y la mayoría de escritorios completos ya traen uno. Si no hay ninguno,
VisorCam avisa y las guarda sin cifrar en `~/.config/VisorCam/config.json`, legible solo por tu
usuario. En escritorios ligeros se puede instalar uno y volver a iniciar sesión:

| Distribución | Comando |
|---|---|
| Debian, Ubuntu | `sudo apt install gnome-keyring` |
| Fedora | `sudo dnf install gnome-keyring` |
| Arch | `sudo pacman -S gnome-keyring` |

### GPU

La opción **Decodificar en la GPU al ampliar** no tiene efecto en Linux: la versión de PyAV que se
instala con `pip` no incluye VA-API, así que el vídeo se decodifica en la CPU.

## macOS

1. Instala Python 3.12 o superior desde <https://www.python.org/downloads/macos/>. El que
   traen las herramientas de Apple suele ser más antiguo y no sirve.
2. Abre **Terminal** y ejecuta:

   ```sh
   cd ~/visorcam
   sh iniciar.sh
   ```

   La primera vez descarga las dependencias.
3. Si macOS pide permiso para **buscar dispositivos en la red local**, acéptalo. Sin él no
   se puede llegar a las cámaras. Se revisa en **Ajustes del Sistema › Privacidad y seguridad ›
   Red local**, donde puede aparecer como Terminal o como Python.
4. Si pide acceso al **Llavero**, elige **Permitir siempre**: ahí se guardan las contraseñas
   de las cámaras.

Para abrirlo con doble clic, crea un acceso en el escritorio desde la carpeta del proyecto:

```sh
printf '#!/bin/sh\nexec sh "%s/iniciar.sh"\n' "$PWD" > ~/Desktop/VisorCam.command
chmod +x ~/Desktop/VisorCam.command
```

La ventana de Terminal que se abre debe quedarse abierta mientras uses VisorCam.

## Primer uso

1. Pulsa **Añadir** y elige la marca.
2. Escribe la IP, el usuario, la contraseña y el número de canales (1 si es una cámara suelta).
3. Pulsa **Probar conexión**. Si es correcta, **Guardar**.
4. Doble clic en el dispositivo para ver todos sus canales, o arrastra cámaras al mosaico.

La [guía de uso](GUIA.md) explica con imágenes todo lo demás.

La configuración no se comparte entre equipos: en cada uno hay que añadir los dispositivos.
Para varios puestos, crea en el NVR un usuario que solo pueda ver. Ten en cuenta que cada
puesto abre una conexión por cámara y los grabadores tienen un máximo.

## Actualizar

- **Windows con el ejecutable:** cierra VisorCam y reemplaza `VisorCam.exe`.
- **Linux y macOS:** cierra VisorCam y, dentro de la carpeta del proyecto, ejecuta `git pull` si
  lo clonaste, o reemplaza la carpeta con un ZIP nuevo. Después borra la carpeta `.venv` para que
  se reinstalen las dependencias, y en Linux vuelve a ejecutar `sh instalar-menu.sh`.

Las cámaras, las vistas y las contraseñas se conservan.

## Desinstalar

Elimina antes los dispositivos dentro de VisorCam, para que también se borren sus contraseñas.
En Linux, quítalo del menú con `sh instalar-menu.sh --quitar`. Después borra el programa y la
carpeta de configuración:

| Sistema | Configuración |
|---|---|
| Windows | `%APPDATA%\VisorCam` |
| Linux | `~/.config/VisorCam` |
| macOS | `~/Library/Application Support/VisorCam` |

Las capturas y grabaciones están en la carpeta `VisorCam` de tu usuario, salvo que la hayas
cambiado en **Opciones**.

## Ver grabaciones del NVR

Selecciona una cámara del mosaico y pulsa **Grabaciones**, o usa **clic derecho › Ver
grabaciones…** sobre la cámara. Funciona con Hikvision y Dahua; las cámaras añadidas como
«Otra (URL RTSP)» no lo admiten.

1. Elige el día. Las zonas azules de la línea de tiempo son las horas con vídeo.
2. Haz clic en una hora para verla. La rueda del ratón acerca la línea hasta 10 minutos.
3. **Espacio** reproduce o pausa, las flechas saltan 10 segundos y **Ctrl+P** guarda una captura.
4. El selector **×1** cambia la velocidad a ×2, ×4 u ×8; también con las teclas **[** y **]**.

A más velocidad, el NVR envía más datos por cámara. Si la red o el equipo no dan abasto, VisorCam
muestra menos imágenes por segundo para no quedarse atrás. Los NVR Hikvision probados envían
hasta unas 4 veces más rápido; en Dahua la velocidad rápida no se ha probado.

### Solo movimiento

Marca **Solo movimiento** (tecla **M**) para ver solo los momentos en que el NVR detectó
movimiento. En la línea de tiempo salen en naranja y la reproducción salta de uno al siguiente,
con 5 segundos de margen a cada lado.

- Los datos salen del registro de alarmas del NVR. La primera vez de cada día puede tardar unos
  segundos.
- La detección de movimiento debe estar activada en cada cámara del NVR (en Hikvision,
  **Configuración › Evento › Detección de movimiento**). Si no lo está, la cámara dirá «Sin
  movimiento registrado en este día».
- Probado con un NVR Hikvision real (DS-7616NI-I2/16P). En Dahua se usan los archivos marcados
  como movimiento, sin probar con un equipo real.
- En zonas con gente casi todo el día, el movimiento es casi continuo: el filtro rinde más en
  zonas tranquilas o de noche.

### Varias cámaras a la misma hora

Pulsa **Añadir cámara** para ver hasta 4 a la vez, de uno o de varios NVR. Todas siguen el mismo
reloj: al reproducir, saltar o pausar, se mueven juntas.

- La línea de tiempo tiene un carril por cámara. El más claro es el de la cámara seleccionada,
  la del borde naranja; haz clic en otra para seleccionarla.
- **Capturar** y **Exportar** usan la cámara seleccionada. El selector de arriba la cambia por
  otra, y **Quitar cámara** la retira.
- Si una cámara no grabó a esa hora, su recuadro lo indica y se incorpora sola cuando empieza su
  grabación. Si ninguna grabó, el reloj salta a la próxima grabación.
- Al empezar, la reproducción espera a que todas tengan imagen, unos segundos como máximo. Si el
  NVR envía tarde una cámara, se vuelve a pedir para alinearla.
- La sincronía es de alrededor de un segundo: cada cámara arranca en un fotograma clave.
- Cada cámara ocupa una sesión de reproducción del NVR.

### Exportar un fragmento

1. Ve al momento donde empieza y pulsa **Marcar inicio** (tecla **I**).
2. Ve a donde termina y pulsa **Marcar fin** (tecla **F**). Para mayor precisión, pausa antes
   de marcar.
3. Pulsa **Exportar**. El vídeo queda en la carpeta **Exportaciones**; **Abrir carpeta** la muestra.

- Se guarda en MP4 con la calidad original, sin recomprimir y sin audio.
- En Hikvision se pide al NVR que lo envíe 4 veces más rápido: 10 minutos tardan unos 3. En Dahua
  va a velocidad normal. Mientras tanto puedes seguir usando el visor, incluso con la ventana de
  grabaciones cerrada.
- Se exporta uno a la vez y ocupa una sesión del NVR.
- El vídeo puede empezar o terminar unos segundos antes o después de lo marcado. Las partes sin
  grabación se omiten. Deja algo de margen en ambos extremos.
- El día y la hora van en el nombre del archivo. En la imagen solo salen si la cámara los muestra.
- Si la cámara graba en H.265 y el vídeo no se abre, usa [VLC](https://www.videolan.org/vlc/).
- Si conviene conservarlo como prueba, guarda también el original desde el propio NVR.

### Requisitos y equipos probados

Requisitos en el equipo:

- **Puerto web** accesible (normalmente el 80). Se cambia en **Editar**; con 443 u 8443 se usa HTTPS.
- Acceso web con autenticación **Digest** y, en Hikvision, **ISAPI** disponible.
- Un usuario con permiso de **reproducción**. Es mejor crear uno para esto que usar `admin`.

Las horas son las del reloj del equipo: conviene tenerlo sincronizado por NTP. Lo más reciente
puede tardar un par de minutos en aparecer; pulsa **Actualizar**. Cada reproducción ocupa una
sesión del NVR; al pausar se libera.

Probado en Windows con los NVR Hikvision DS-7616NI-I2/16P y DS-7616NI-K2.
La exportación se probó en Windows con un NVR Hikvision real; la vista de 4 cámaras sincronizadas, también con un NVR Hikvision real. Con Dahua solo se ha probado con un equipo simulado. En Linux y macOS aún no se ha probado.

Para comprobar tus equipos guardados y obtener un informe sin direcciones ni contraseñas:

```powershell
.\VisorCam.exe --probar-grabaciones informe.txt
```

## Problemas frecuentes

| Síntoma | Solución |
|---|---|
| «Usuario o contraseña rechazados» | Corrige los datos en **Editar**. Si son correctos, el equipo puede tener tu IP bloqueada por intentos anteriores: espera unos 30 minutos o reinícialo |
| «El dispositivo no responde» | Comprueba la IP, que estés en la misma red o VPN y que ningún firewall bloquee el puerto 554 |
| «Conexión rechazada» | RTSP desactivado o en otro puerto: revisa la configuración de red de la cámara |
| «El canal no existe» | Pusiste más canales de los que tiene el equipo |
| «El dispositivo rechazó el stream» | Suele ser el máximo de conexiones del NVR: cierra otros visores |
| Grabaciones: «El puerto web no responde» | Revisa el **Puerto web** en **Editar** y que el firewall lo permita |
| Grabaciones: «no tiene permiso» o «no aceptó el usuario» | Da permiso de reproducción a ese usuario en el NVR y pulsa **Reconectar** |
| Grabaciones: las horas salen desplazadas | Compara el reloj del NVR; si es correcto, genera el informe de grabaciones |
| La imagen se corta o salta | Baja los fps o el bitrate del substream, o usa cable en vez de Wi-Fi |
| Linux: `could not load the Qt platform plugin "xcb"` | Falta `libxcb-cursor0` (`xcb-util-cursor` en Fedora y Arch): repite el paso 1 de Linux |
| Linux: `Failed to register with host portal` en la terminal | Es un aviso inofensivo: VisorCam funciona igual |
| `No matching distribution found for av` | Python o el sistema son anteriores a los mínimos de la tabla inicial |
| macOS 13: `No matching distribution found for PySide6-Essentials` | Python 3.15 es demasiado nuevo para ese sistema: instala Python 3.14 y repite |
| Linux: `ensurepip is not available` | En Debian y Ubuntu, instala `python3-venv`, borra la carpeta `.venv` y repite |
| Linux: VisorCam no aparece en el menú | Cierra sesión y vuelve a entrar; algunos escritorios solo leen el menú al iniciar |
| macOS: ninguna cámara responde, pero el ping funciona | Activa el permiso de **Red local** (paso 3 de macOS) |
| Windows: falla la instalación desde el código | La ruta es demasiado larga: mueve el proyecto a `C:\VisorCam` |

Para pedir ayuda, genera un informe. No incluye contraseñas ni direcciones de cámaras:

```sh
# Linux y macOS, dentro de la carpeta del proyecto
.venv/bin/python -m visorcam --diagnostico informe.txt
```

```powershell
# Windows, en la carpeta del ejecutable
.\VisorCam.exe --diagnostico informe.txt
```
