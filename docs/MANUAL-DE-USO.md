# Descargador HiFi 2 · Manual de uso

Descargador HiFi 2 baja música de TIDAL, Qobuz y Apple Music al teléfono. Cada álbum queda en la biblioteca con su portada, sus etiquetas y, en Apple Music, sus letras sincronizadas.

## 1. Antes de empezar

Necesitas:
- Una cuenta activa en el servicio que vayas a usar. Para la calidad máxima, la suscripción debe incluirla.
- La app instalada con su APK. Si ya la tienes, instala la nueva encima con `adb install -r` (no la desinstales, porque se pierden los inicios de sesión).
- El Separador de Pistas, versión 4.8 o superior, si quieres revisar las descargas antes de importarlas.

## 2. Conectar tus cuentas

Abre **Ajustes** (el ícono de engranaje) y ve a la sección **Cuentas**. Conecta solo los servicios que uses.

### TIDAL
1. Deja vacío el campo de texto y pulsa **Login TIDAL**. La app muestra un enlace.
2. Abre el enlace en el navegador y entra con tu cuenta de TIDAL.
3. La página muestra un aviso «Oops». Copia la dirección completa de esa página.
4. Pégala en el campo de texto y pulsa **Login TIDAL** otra vez.

### Qobuz
1. Pega tu token de Qobuz en el campo de texto.
2. Pulsa **Login Qobuz**.

### Apple Music
1. En el navegador de tu PC o teléfono, entra a music.apple.com con tu cuenta.
2. Exporta las cookies de ese sitio con una extensión tipo «cookies.txt» (formato Netscape). Debe incluir la cookie `media-user-token`.
3. En Ajustes › Cuentas, pulsa **Elegir cookies.txt** y selecciona el archivo (también puedes pegar su contenido en el cuadro de texto). Luego pulsa **Login Apple Music**.
4. Si la app responde con un error, revisa que tu cuenta tenga suscripción activa y que las cookies sean recientes.

Las cuentas se guardan solo en el teléfono. Nunca se suben a ningún lado.

## 3. Descargar

### Desde la app
1. Pega el enlace en el campo de la pantalla principal, o pulsa **📋 Pegar** para usar lo que tienes copiado.
2. Puedes pegar varios enlaces juntos; la app los separa sola.
3. Pulsa **⬇ Descargar**.
4. Si hay enlaces de Apple Music, aparece el selector de codec (ver sección 4). Elige uno y confirma.

### Desde otra app
Desde TIDAL, Qobuz o Apple Music pulsa **Compartir** y elige **Descargador HiFi**. La descarga empieza sola.

La app también detecta un enlace copiado en el portapapeles cuando vuelves a ella.

### Qué hace la app mientras descarga
Cada descarga pasa por estas etapas: consultando el origen, descargando, revisando portadas, validando calidad y listo. La barra muestra el avance en porcentaje. Puedes tener hasta 5 descargas a la vez, y siguen aunque cierres la app, porque corren en segundo plano.

## 4. Elegir el codec de Apple Music

Cuando descargas un enlace de Apple Music, la app pregunta qué codec usar:

| Codec | Calidad | Cuándo usarlo |
|---|---|---|
| AAC | Con pérdida | Siempre disponible. Es la opción más rápida y la que funciona sin más requisitos. |
| ALAC | Sin pérdida, hasta 24/192 | Si quieres calidad sin pérdida y tu suscripción la incluye. |
| Dolby Atmos | E-AC-3, 768 kbps | Solo para álbumes que tienen versión Atmos. |
| Dolby Digital | AC-3, 640 kbps | Para equipos que solo reproducen Dolby Digital. |

Si la canción o el álbum no tiene la versión que elegiste, la descarga falla y la app dice por qué.

## 5. Revisar cada descarga

Cada descarga termina con una **validación de calidad**. Hay cuatro resultados posibles:

- **✔ Idénticas a la calidad de origen:** TIDAL o Qobuz informaron la calidad de cada pista y coincide. Se importa sola si la opción de importación directa está activa.
- **✖ Por debajo del origen:** alguna pista llegó con menos calidad de la que ofrece el servicio. Queda en **Para revisar**. El resumen explica la causa, por ejemplo si tu cuenta no tiene Hi-Res habilitado.
- **⚠ Sin comparar:** no se pudo comparar con el origen. Las descargas de Apple Music siempre quedan aquí, porque Apple no informa la calidad real por API. Tú decides si las importas.
- **Sin datos:** el enlace es una playlist, un artista o un mix, y no tiene un origen para comparar.

En Apple Music, además, la app revisa cada canción: portada, título, artista, artista del álbum, álbum, año y número de pista. Si falta algo, aparece en el detalle. También cuenta las canciones sin letra sincronizada, pero eso no es un error: Apple no tiene letra para todos los temas.

## 6. Importar a la biblioteca

Hay dos caminos:

- **Importación directa:** en **Ajustes**, con la opción *Importar directo a la Biblioteca cuando la calidad coincide con el origen* activada, las descargas que pasan la validación se importan solas. Las que quedan en **Para revisar** o **Sin comparar** esperan a que decidas.
- **Analizar en el Separador:** si desactivas la importación directa, cada descarga se abre en **🔍 Analizar** del Separador de Pistas. Ahí revisas y decides.

Para importar varias a la vez usa **📚 Importar todo**. Esta opción importa todo lo que no esté en **Para revisar**. Las descargas que quedan en **Sin comparar** también se importan, así que revísalas antes si te importa.

Al importar, cada álbum queda en la biblioteca en esta carpeta:

```
Download/Musica/Biblioteca/Artista/Año - Álbum/
```

Las letras sincronizadas (`.lrc`) se mueven junto a cada canción. Si un álbum tiene discos múltiples, todas las partes quedan en una sola carpeta, numeradas en orden.

## 7. Corregir o descartar una descarga

Cada descarga en la lista tiene estas acciones:

- **↻ Desde cero:** borra lo descargado y vuelve a bajarlo completo. Úsalo si la calidad no fue la esperada.
- **✔ Validar:** vuelve a comparar la descarga con el origen. Útil después de cambiar algo en tu cuenta.
- **🔍 Abrir en el Separador:** pasa la descarga al Separador para revisarla.
- **✕ Cancelar:** detiene una descarga en curso.
- **✕ Quitar de la lista:** la saca de la lista, sin borrar los archivos.
- **✕ Quitar:** borra la descarga de DescargasHiFi de forma permanente. No se importa a la biblioteca.

Al pulsar **🗑 Vaciar** se cancelan las descargas en curso, se borra de DescargasHiFi todo lo que no se ha importado y se limpia la lista. Lo que ya está en la biblioteca no se toca.

## 8. Problemas frecuentes

- **«No hay sesión de Apple Music»:** conecta Apple Music en Ajustes › Cuentas.
- **«Falta media-user-token»:** exportaste las cookies sin estar conectado a Apple Music. Entra a music.apple.com y vuelve a exportarlas.
- **«No pude comprobar la sesión de Apple Music»:** revisa la conexión a internet y que las cookies sean recientes.
- **«FFmpeg no está configurado todavía»:** reinicia la app. Si sigue, pulsa **🔍 Probar FFmpeg** en Ajustes.
- **«Falta mp4decrypt»:** la APK no trae ese binario. Instala la versión más reciente.
- **Una canción aparece sin portada:** la app lo indica en el detalle. Vuelve a descargar la descarga con **↻ Desde cero**.
- **Una descarga quedó en «Para revisar»:** lee el resumen. La causa más común es que tu cuenta no incluye la calidad que pediste.
- **Un álbum de Apple no tiene letras:** Apple no tiene letra sincronizada para ese tema. No es un error.

## 9. Preguntas frecuentes

**¿Las descargas de Apple Music son de calidad original?**
Solo si eliges ALAC, Atmos o Dolby Digital. AAC es con pérdida.

**¿Puedo descargar con la app cerrada?**
Sí. Las descargas corren en segundo plano, con una notificación.

**¿Se pierden mis cuentas si instalo una versión nueva?**
No, siempre que la instales encima sin desinstalar.

**¿Dónde quedan mis descargas mientras no las importo?**
En `Music/DescargasHiFi/pendientes`. Al importar, la carpeta de cada descarga se borra.
