# Guía de uso de VisorCam

Esta guía explica, paso a paso y con imágenes, cómo ver tus cámaras y lo que grabó el NVR. Para
instalar el programa, consulta el [manual de instalación](MANUAL.md).

> Las imágenes de esta guía usan cámaras simuladas: por eso se ven colores y un cuadro blanco en
> lugar de vídeo real.

**Contenido:** [La ventana principal](#la-ventana-principal) ·
[Añadir una cámara o un NVR](#añadir-una-cámara-o-un-nvr) · [Ver las cámaras](#ver-las-cámaras) ·
[Capturas y grabaciones](#capturas-y-grabaciones-en-tu-equipo) ·
[Ver lo grabado en el NVR](#ver-lo-grabado-en-el-nvr) · [Varias cámaras a la vez](#varias-cámaras-a-la-vez) ·
[Solo movimiento](#solo-movimiento) · [Exportar un vídeo](#exportar-un-vídeo) ·
[Atajos de teclado](#atajos-de-teclado) · [Si algo no funciona](#si-algo-no-funciona)

---

## La ventana principal

![Ventana principal con cuatro cámaras](docs/img/principal.png)

- **Arriba**, la barra de herramientas: los mosaicos (1, 4, 9, 16… cámaras), **Vistas**,
  **Capturar**, **Grabar**, **Grabaciones**, **Pantalla completa** y **Nueva ventana**. Si la
  ventana es estrecha, el resto de botones aparece al pulsar **»** a la derecha.
- **A la izquierda**, la lista de cámaras. Cada NVR se despliega en sus canales. Con **Buscar
  cámara** encuentras una por su nombre.
- **En el centro**, el mosaico. La cámara seleccionada tiene el borde naranja.

El botón **Cámaras** muestra u oculta la lista, para dejar más espacio al vídeo.

---

## Añadir una cámara o un NVR

1. Pulsa **Añadir**, abajo a la izquierda.
2. Rellena los datos:

   ![Datos de un dispositivo](docs/img/anadir.png)

   | Campo | Qué poner |
   |---|---|
   | **Marca** | Hikvision, Dahua u **Otra (URL RTSP)** para otras marcas |
   | **Nombre** | Como quieras verlo en la lista, por ejemplo «NVR Oficina» |
   | **IP o dominio** | La dirección del NVR o de la cámara en tu red |
   | **Puerto RTSP** | Normalmente 554 |
   | **Puerto web** | Normalmente 80; se usa para ver las grabaciones del NVR |
   | **Usuario y contraseña** | Los del NVR. Mejor un usuario que solo pueda ver y reproducir |
   | **Canales** | Cuántas cámaras tiene el NVR; 1 si es una cámara suelta |
   | **Transporte** | Déjalo en TCP |

3. Pulsa **Probar conexión**. Si dice «Conexión correcta», pulsa **Guardar**.

> Si la contraseña es incorrecta, VisorCam lo intenta una sola vez y se detiene, para que el NVR
> no bloquee tu equipo. Corrígela con **Editar**.

Para cambiar o quitar un dispositivo, selecciónalo en la lista y pulsa **Editar** o
**Eliminar**. Con **clic derecho** sobre él tienes también **Cambiar nombre…** y **Reconectar**.

---

## Ver las cámaras

- **Doble clic en un NVR** de la lista: muestra todos sus canales.
- **Doble clic en una cámara**, o **arrastrarla** a una celda: la pone en el mosaico.
- **Arrastrar una celda sobre otra:** las intercambia.
- **Doble clic en una celda:** la amplía a toda la ventana. Otro doble clic, o **Esc**, vuelve
  al mosaico.
- **Supr:** quita la cámara seleccionada del mosaico.

Elige la forma del mosaico con los iconos de la barra. Hay formas con una cámara grande y varias
pequeñas, y **Personalizar** permite hasta 8 × 8.

![Mosaico con una cámara grande y cinco pequeñas](docs/img/mosaico.png)

**Clic derecho en una celda** ofrece: **Ampliar**, **Capturar imagen**, **Grabar**, **Ver
grabaciones…**, **Calidad**, **Reconectar** y **Quitar del mosaico**.

> **Calidad.** En el mosaico se usa la calidad baja del NVR, que consume poca red, y al ampliar
> se pasa a la alta. En **Calidad** puedes fijar una para esa celda.

### Guardar un mosaico

Coloca las cámaras como quieras y pulsa **Vistas › Guardar mosaico actual…**. Después lo abres
desde el mismo menú **Vistas**. Al cerrar VisorCam, el último mosaico se recuerda.

### Pantalla completa y segundo monitor

- **F11** o **Pantalla completa**: oculta todo menos el vídeo. **Esc** para salir.
- **Nueva ventana**: abre otro mosaico, por ejemplo para llevarlo a un segundo monitor.

---

## Capturas y grabaciones en tu equipo

Selecciona una cámara del mosaico y:

- **Capturar** (**Ctrl+P**): guarda una foto en JPG.
- **Grabar** (**Ctrl+R**): empieza a grabar en tu equipo, en MKV y con la calidad original.
  Otra pulsación la detiene. La celda muestra un punto rojo arriba a la derecha mientras graba.

Se guardan en la carpeta **VisorCam** de tu usuario. Para abrirla o cambiarla:
**Opciones › Abrir carpeta de capturas y grabaciones** o **Cambiar carpeta…**.

---

## Ver lo grabado en el NVR

Selecciona una cámara y pulsa **Grabaciones**, o haz **clic derecho › Ver grabaciones…**.

![Ventana de grabaciones](docs/img/grabaciones.png)

1. **Elige el día** con el calendario, o con **Día anterior** y **Día siguiente**.
2. **Mira la línea de tiempo:** las zonas azules son las horas con vídeo.
3. **Haz clic en una hora** para verla. La **rueda del ratón** acerca la línea, hasta 10
   minutos, para elegir con precisión. **Ver 24 h** vuelve al día completo.
4. **Controla la reproducción** con los botones de abajo:

| Botón | Qué hace |
|---|---|
| **Reproducir / Pausar** | También con la barra espaciadora |
| **−1 min, −10 s, +10 s, +1 min** | Saltos; las flechas ← y → saltan 10 segundos |
| **×1** | Velocidad: ×1, ×2, ×4 u ×8; también con las teclas **[** y **]** |
| **Ir a la hora** | Escribe la hora en la casilla de al lado y pulsa el botón |
| **Capturar** | Guarda una foto de lo que se ve |

> Lo más reciente puede tardar un par de minutos en aparecer: pulsa **Actualizar**.

---

## Varias cámaras a la vez

Pulsa **Añadir cámara** para ver hasta 4 cámaras a la misma hora, del mismo NVR o de otros.
Todas avanzan juntas: al pausar, saltar o cambiar la velocidad, se mueven a la vez.

![Cuatro cámaras sincronizadas](docs/img/varias.png)

- La línea de tiempo tiene una franja por cámara. La más clara es la de la cámara seleccionada.
- **Haz clic en una cámara** para seleccionarla: se marca con borde naranja. **Capturar** y
  **Exportar** usan esa cámara.
- El selector de arriba a la izquierda cambia la cámara seleccionada por otra, y **Quitar
  cámara** la retira.
- Si una cámara no grabó a esa hora, su recuadro lo indica y se incorpora sola cuando empieza su
  grabación.

---

## Solo movimiento

Marca **Solo movimiento**, arriba a la derecha, o pulsa la tecla **M**. VisorCam muestra en
naranja los momentos en que el NVR detectó movimiento y reproduce solo esos, saltando de uno al
siguiente.

![Solo movimiento: los momentos con movimiento salen en naranja](docs/img/movimiento.png)

- Sirve para revisar rápido una noche o un fin de semana. En zonas con gente todo el día casi
  todo es movimiento.
- Para que funcione, la **detección de movimiento debe estar activada** en las cámaras del NVR.
  Si no lo está, la cámara dice «Sin movimiento registrado en este día».

---

## Exportar un vídeo

Para guardar un fragmento como vídeo y, por ejemplo, enviarlo o entregarlo:

1. Ve al momento donde empieza y pulsa **Marcar inicio** (tecla **I**).
2. Ve a donde termina y pulsa **Marcar fin** (tecla **F**). La línea de tiempo marca el
   fragmento en amarillo.
3. Pulsa **Exportar**.

![Fragmento marcado, listo para exportar](docs/img/exportar.png)

- Se guarda en MP4 con la calidad original, en la carpeta **Exportaciones**. **Abrir carpeta**
  te lleva a ella.
- En Hikvision tarda alrededor de la cuarta parte de lo que dura el fragmento. Mientras tanto
  puedes seguir usando el visor, y **Cancelar exportación** lo detiene.
- El vídeo puede empezar o terminar unos segundos antes o después de lo marcado: deja algo de
  margen.
- Si el vídeo no se abre en tu reproductor, prueba con [VLC](https://www.videolan.org/vlc/).

> Si el vídeo puede servir como prueba, guarda también una copia descargada desde el propio NVR.

---

## Atajos de teclado

| Ventana principal | |
|---|---|
| **F11** | Pantalla completa |
| **Esc** | Salir de pantalla completa o volver al mosaico |
| **Ctrl+P** | Capturar la cámara seleccionada |
| **Ctrl+R** | Grabar o detener la grabación de la cámara seleccionada |
| **Supr** | Quitar la cámara seleccionada del mosaico |

| Ventana de grabaciones | |
|---|---|
| **Espacio** | Reproducir o pausar |
| **← / →** | Atrás o adelante 10 segundos |
| **[ / ]** | Bajar o subir la velocidad |
| **M** | Solo movimiento |
| **I / F** | Marcar inicio o fin del fragmento |
| **Ctrl+P** | Capturar |

---

## Si algo no funciona

| Lo que ves | Qué hacer |
|---|---|
| «Usuario o contraseña rechazados» | Corrige los datos en **Editar**. Si son correctos, el NVR puede haber bloqueado tu equipo por intentos anteriores: espera unos 30 minutos |
| «El dispositivo no responde» | Comprueba que estás en la misma red o conectado por VPN |
| La imagen se corta o salta | Usa cable en lugar de Wi-Fi, o baja la calidad con **clic derecho › Calidad** |
| Grabaciones: «El puerto web … no responde» | Revisa el **Puerto web** en **Editar** |
| Grabaciones: «no tiene permiso» | Pide que den permiso de reproducción a tu usuario en el NVR |

Hay más soluciones en el [manual](MANUAL.md#problemas-frecuentes). Si necesitas ayuda, el
manual explica cómo generar un informe sin contraseñas ni direcciones.
