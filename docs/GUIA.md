# Guia rapida (espanol)

Los pasos esenciales para que el timbre del portero WiBox suene en tu Android como una llamada. Los detalles y todas
las opciones estan en el [README](../README.md) (en ingles).

## Que necesitas

- Un **Fermax WiBox** con el firmware [wibox-media](https://github.com/cmos486/wibox-media), sus entidades MQTT en
  Home Assistant y el RTSP **con backchannel de audio** (sin el, el visitante no te oye ni oye los mensajes).
- **Home Assistant 2026.x** y la **app Companion** de Home Assistant en cada movil.
- **WebRTC Camera (AlexxIT) 3.7 o superior**, con su go2rtc reproduciendo la camara del WiBox.
- Para usarlo **fuera de casa**: el puerto **8555 (TCP y UDP)** de go2rtc abierto hacia fuera, su direccion publica en
  `webrtc: candidates` de go2rtc, y Home Assistant accesible por HTTPS desde fuera con esa direccion como **URL
  externa** (Ajustes > Sistema > Red).
- Android 8 o superior.

## Instalacion

1. **Integracion** (Home Assistant 2026.11 o superior): Ajustes > **Marketplace** > menu (tres puntos) > anadir
   repositorio personalizado ("Add from link") con `cmos486/wibox-intercom-call`, categoria Integracion. Hace falta
   tener una cuenta de GitHub conectada al Marketplace. Instala "WiBox Intercom Call" y reinicia Home Assistant. Las
   actualizaciones salen en el propio Marketplace y requieren reiniciar HA.
   Con Home Assistant 2026.10 o anterior: HACS > menu > Repositorios personalizados >
   `https://github.com/cmos486/wibox-intercom-call`, tipo Integracion; instala y reinicia.
2. **Anadir el portero** (en HA): Ajustes > Dispositivos y servicios > Anadir integracion > WiBox Intercom Call. Elige
   el evento de llamada, la camara, el boton de abrir puerta, el sensor de puerta (opcional) y los moviles que suenan.
3. **App** (en el movil): instala `wiboxcall-<version>.apk` desde
   [releases](https://github.com/cmos486/wibox-intercom-call/releases). Se actualiza sola desde Ajustes > Acerca de.

## Emparejar el movil

1. **En HA**: la integracion > Configurar > **Emparejar un movil**, elige el movil. Sale un codigo QR.
2. **En el movil**: WiBox Call > Ajustes > **Emparejar este movil** > Escanear codigo QR. Sale "Codigo leido".
3. **En HA**: pulsa Enviar, elige **como se avisa** a ese movil (abrir la app, recomendado; notificacion; o ambas) y
   envia el portero al movil. La pantalla del movil cambia sola.
4. **En HA**: Configurar > **Enviar un timbre de prueba**.

## Permisos de Android

- **App de Home Assistant**: "Mostrar sobre otras apps" (Ajustes de Android > Apps > Home Assistant) y bateria **sin
  restricciones**. Sin lo primero solo llega la notificacion. Compruebalo con WiBox Call > Ajustes > **Probar apertura
  automatica**.
- **No molestar**: permite las alarmas y activa "Sonar en No molestar" en WiBox Call > Ajustes > Sonido y vibracion del
  timbre.
- **WiBox Call**: notificaciones y microfono.

## Opciones (Configurar en HA)

- **Moviles y ajustes**: duracion maxima de llamada (150 s por defecto: una llamada ocupa el bus del portero),
  video mientras suena (apagado por defecto: un visor de video puede ocupar el bus VDS y bloquear el monitor de casa),
  velocidad de la voz de los mensajes (0.8x) y repetir el mensaje.
- **Opciones rapidas**: hasta cuatro botones. **Mensajes predefinidos** (marca varios), **mensaje propio** (con
  "Mensaje + abrir la puerta" y la espera antes de abrir) o **accion**. Marca **Previsualizar** en el formulario de un
  mensaje para oirlo en el navegador antes de guardarlo.

## Uso diario

- **Contestar**: desliza Contestar; el boton rojo rechaza. Desde la pantalla de timbre puedes abrir o mandar un
  mensaje sin contestar.
- **Hablar**: manten "Manten para hablar"; desliza hacia arriba o pulsa dos veces para dejar el microfono abierto.
- **Abrir**: manten pulsado "Abrir puerta" hasta que se llene (1 s, ajustable de 0,5 a 2 s en Ajustes de la app). Un
  toque corto solo muestra "Manten pulsado para abrir".
- **Mensajes sin llamada**: en Ajustes de la app, "Al abrir la app" > Pantalla de mensajes (sin video).
- **Historial**: Ajustes > Llamadas recientes.
- **Diagnostico**: Ajustes > Compartir diagnostico de llamadas; durante una llamada, pulsacion larga en el contador.

## Problemas frecuentes

- **No suena**: "Mostrar sobre otras apps" y bateria sin restricciones en la app de Home Assistant; prueba la apertura
  automatica; revisa No molestar.
- **Pantalla negra**: la camara debe verse en HA con WebRTC Camera; fuera de casa, puerto 8555 y URL externa.
- **Sin audio**: backchannel activado en el firmware, permiso de microfono; si tu voz se corta, desactiva la
  cancelacion de eco.
- **El enlace de previsualizacion abre el dashboard**: actualiza la integracion a 0.3.4 o superior.
- **Textos viejos tras actualizar**: reinicia HA y recarga el navegador sin cache (Ctrl+Shift+R).
