# Migración a gamdl 5.0 en Descargador HiFi (Android)

Documento de trabajo del 29-12-2026. Explica qué se hizo, por qué, cómo compilar, qué errores aparecieron y cómo se resolvieron, y qué falta. Está pensado para retomar el trabajo sin repetir los pasos.

## 1. Estado actual

- Rama: `gamdl-5-android` (sin fusionar hasta este documento). Destino previsto: `main`.
- Login de Apple Music: **funciona**. Desde Ajustes, con correo y clave de Apple Account, la app guarda la sesión y Ajustes muestra «Sesión de Apple Music activa».
- Descarga de un álbum Apple Music en **ALAC**: **funciona**. En el teléfono se vio un avance de 36 % con unos 900 MB descargados.
- La APK se compila en el PC del usuario (Windows, Android Studio o `tools\compilar.py`). Desde el entorno de trabajo no se puede compilar Android (no hay Android SDK ni Gradle).

## 2. Objetivo original

El proyecto descargaba Apple Music con una versión vendorizada de gamdl 2.4.2, un Wrapper y un login por cookies exportadas de `music.apple.com`. Se decidió:

1. Migrar a **gamdl 5.0**, que trae su propio cliente de Apple Account (`apple-auth`) y no necesita Wrapper ni cookies.
2. Quitar el código vendorizado de gamdl 2.4.2 y el parche `apple_api_parche.py`.
3. Reemplazar el login por cookies por un formulario de correo, clave y código de dos factores.
4. Dejar la descarga en `gamdl rip` con las opciones de gamdl 5.0.

## 3. Commits de la rama

| Commit | Qué hace |
|---|---|
| `4389e39` | Migración a gamdl 5.0: borra gamdl 2.4.2 y `apple_api_parche.py`, instala el wheel desde `app/libs/`, reescribe el login y la descarga en `motor.py`, cambia `AppleLoginActivity.kt`, README y manual. |
| `b688af1` | Diagnóstico del error nativo en `motor.py` (`_diagnostico_nativo`) y wheel de gamdl sin la dependencia `libpython3.so`. |
| `d6f1797` | Corrige la importación de la CLI: `from gamdl.cli.main import main`. |
| `9387c67` | Ajustes actualiza el estado de Apple Music al volver de la pantalla de login. |

Este documento se agrega después de `9387c67`.

## 4. Login de Apple Music

### 4.1 Flujo

1. En Ajustes, el botón **Iniciar sesión Apple Music** abre `AppleLoginActivity`.
2. La pantalla pide correo y clave. Al pulsar **Iniciar sesión** llama a `login_apple_iniciar(correo, clave)` en Python.
3. `login_apple_iniciar` arranca un hilo (`_login_apple_hilo`) que ejecuta `AppleMusicApi.from_apple_auth(...)` de gamdl dentro de su propio bucle `asyncio`.
4. Si Apple pide un código de verificación, el hilo espera (hasta 600 s) un evento. La pantalla muestra el campo de código cuando `login_apple_estado()` devuelve `PIDE_CODIGO`. Al enviarlo, la app llama a `login_apple_codigo(codigo)` y el hilo continúa.
5. Mientras corre, `login_apple_estado()` devuelve `EN_CURSO`. Al terminar devuelve `✅ Sesión de Apple Music activa.` o `❌ <motivo>`.
6. La pantalla muestra «Sesión de Apple Music guardada» y se cierra.

### 4.2 Archivo de sesión

La sesión se guarda en:

```
<RUTA_MUSICA>/.gamdl_home/.gamdl/apple-auth.json
```

con `RUTA_MUSICA = /storage/emulated/0/Music/DescargasHiFi`. La función `_gamdl_home()` fija `HOME` a esa carpeta, porque en Android la carpeta del código es de solo lectura.

**Riesgo abierto:** el archivo queda en almacenamiento compartido. Ver sección 9.

### 4.3 Funciones de `motor.py` relacionadas

- `_apple_auth_path()`: ruta de `apple-auth.json`.
- `_apple_conectado()`: devuelve `(True, "")` si el archivo existe; si no, `(False, "No hay sesión de Apple Music. Inicia sesión en Ajustes.")`.
- `login_apple_iniciar(email, password)`, `login_apple_codigo(codigo)`, `login_apple_estado()`.
- `_diagnostico_nativo()`: se agrega al mensaje de error si el login falla. Intenta importar `gamdl._native` y crear la biblioteca de Apple Account, y muestra la excepción real. Existe porque gamdl oculta el error original (ver sección 6.3).

## 5. Descarga de Apple Music

`_descargar_apple(id_trabajo, url, carpeta, codec)` ejecuta la CLI de gamdl dentro del mismo proceso Python:

```
gamdl --no-config rip <url>
  --apple-auth-path <apple-auth.json>
  --output-dir <carpeta>
  --temp-path <.gamdl_home/temp>
  --song-codec-priority <codecs>
  --overwrite
```

Mapa de códecs (`_CODEC_APPLE`):

| Opción de la app | `--song-codec-priority` |
|---|---|
| `auto` | `alac,aac` |
| `alac` | `alac,aac` |
| `atmos` | `atmos,alac,aac` |
| `aac` | `aac` |

Notas:
- Se llama con `from gamdl.cli.main import main as gamdl_main` y `gamdl_main(args=..., prog_name="gamdl", standalone_mode=False)`, bajo `_APPLE_LOCK` (una descarga a la vez).
- gamdl 5.0 no usa ffmpeg ni `mp4decrypt` en la ruta de Apple, así que se quitaron las comprobaciones de esas herramientas en esta ruta. `_ruta_mp4decrypt` quedó en el código pero sin uso.
- Si la descarga no deja audio real, `motor.py` lo informa con el mensaje «Apple Music no entregó ninguna pista con audio utilizable».

## 6. Wheel de gamdl 5.0 para Android

### 6.1 Por qué hace falta

gamdl 5.0 trae un módulo nativo Rust (`gamdl._native`, con pyo3) y, dentro de él, el SDK de Apple Account en C++ (`apple-auth` 0.1.5) estáticamente enlazado. Ni el wheel de PyPI ni el de desktop sirven para Chaquopy en Android, así que se construye un wheel `cp312-android_24_arm64_v8a` con las herramientas de Chaquopy.

### 6.2 Cómo se construyó

Se hizo en el PC del usuario, en WSL Ubuntu 24.04:

- Chaquopy 16.1, Python 3.12.15, con `build-wheel.py` en `~/chaquopy/server/pypi`. Comando: `./build-wheel.py --python 3.12 --abi arm64-v8a gamdl`.
- NDK r30.0.16248370 Linux en `~/android-sdk/ndk/30.0.16248370`. El NDK de Windows no sirve desde WSL (`llvm-ar does not exist`).
- Rust y cargo en `~/.cargo`.
- Parches locales en `~/chaquopy` (no están en este repo):
  - `build-wheel.py`: agrega `~/.cargo/bin` al `PATH` (sin eso, `rustup: No such file or directory`).
  - `build-wheel.py`: en el bucle de symlinks, crea el enlace solo si `not exists(...)` (evita `ln: File exists` para `libpython.so`).
  - `packages/gamdl/patches/android_cxx.patch`: en `native/build.rs`, rama `target.contains("android")` que enlaza `python3.12`, `c++_static` y `static=c++abi`.
- El wheel resultante quedó en `app/libs/gamdl-5.0-1-cp312-cp312-android_24_arm64_v8a.whl`.

### 6.3 Errores de la construcción y su solución

1. **`rustup: No such file or directory`** aunque `which rustup` funcionaba: el `PATH` del proceso no incluía `~/.cargo/bin`. Se corrigió en `build-wheel.py`.
2. **`ln: File exists`** para `libpython.so`: `libpython3.12.so` y `libpython3.so` apuntaban al mismo enlace. Se corrigió con `not exists`.
3. **`undefined symbol: PyDict_GetItemWithError`** al enlazar Rust: el `libpython3.so` del target es un forwarder que no exporta esos símbolos. Se intentó reemplazarlo por un symlink, pero Chaquopy excluye symlinks de sus librerías disponibles y falló. La solución fue enlazar `python3.12` directo en `build.rs`.
4. **`undefined symbol: __cxa_rethrow`** desde `libc++_static.a`: faltaba `c++abi`. Se agregó `static=c++abi`. Con eso compiló (58,74 s) y el wheel se generó.
5. **Error en el teléfono: `dlopen failed: library "libpython3.so" not found`.** El `_native.so` del wheel pedía `libpython3.so` como `NEEDED` (pyo3 lo enlaza para abi3), y el APK no lo trae. Esto hacía que `store_library()` de gamdl fallara al importar `_native` y mostrara «The bundled Apple Account client is unavailable. Reinstall or rebuild Gamdl.».
   - **Solución aplicada:** `patchelf --remove-needed libpython3.so gamdl/_native.so` y repackado del wheel con `wheel pack`. Verificado: 169 entradas, `NEEDED` queda con `libpython3.12.so`, `libdl.so`, `libm.so` y `libc.so`.
   - **Pendiente de fondo:** dejarlo bien en el código fuente (ver sección 9).

### 6.4 Por qué el error de gamdl no mostraba la causa

`src/gamdl/api/apple_music/app/client.py`, función `store_library()`, captura `ImportError`, `OSError`, `AttributeError`, `RuntimeError` y `ValueError`, y lanza un `AppleStoreError` genérico. Por eso el mensaje de la app no decía que el problema era `dlopen`. `_diagnostico_nativo()` existe para mostrar la excepción real.

## 7. Compilar

### 7.1 Con el script del proyecto (recomendado)

En PowerShell, dentro de la carpeta del repo:

```
cd C:\Proyectos\descargador-hifi-2
python tools\compilar.py
```

`tools/compilar.py`:
- copia el repo a `%LOCALAPPDATA%\DescargadorHiFi\compilar` (fuera de OneDrive y sin espacios);
- usa el Android SDK de `C:\CastHiFi\Herramientas` o `ANDROID_HOME`;
- busca un JDK entre 17 y 24 (prefiere 17);
- ejecuta `:app:assembleDebug` y las pruebas;
- deja la APK en `salida\` (ignorada por git) y el log en `salida\compilar.log`;
- si hay un teléfono por `adb`, instala encima (`adb install -r`), sin desinstalar.

Opción `--sin-adb`: compila sin instalar.

### 7.2 Con Android Studio

1. *File › Open* y elegir la carpeta del repo.
2. Al abrir, Android Studio puede pedir un JDK: elegir **Use JVM 21** (Gradle 8.14.3 acepta de 8 a 24).
3. Puede ofrecer *parallel sync*: se puede aceptar.
4. *Build › Build Bundle(s) / APK(s) › Build APK(s)*.
5. La APK queda en `app/build/outputs/apk/debug/`.

### 7.3 Archivos locales que aparecen en `git status` al compilar

- `local.properties` (lo escribe Android Studio, con `sdk.dir`): no se versiona.
- `gradle.properties`: Android Studio agrega `org.gradle.tooling.parallel=true`. No se versionó; el usuario lo tiene como respaldo local.

## 8. Otros cambios del trabajo

- `app/build.gradle.kts`: la sección `pip { install(...) }` instala el wheel `libs/gamdl-5.0-…whl`. Los demás paquetes Python (`pycryptodome`, `pydantic_core`, `pywidevine`, `tidaler`, `qobuz-cli`, `yt-dlp`, etc.) siguen igual.
- `README.md`: la línea de Apple Music ahora pide iniciar sesión con el correo y la clave de la Apple Account desde Ajustes › Apple Music.
- `docs/MANUAL-DE-USO.md`: se quitaron las referencias a `cookies.txt` y se describe el login nuevo.
- `app/src/main/java/cl/den/descargadorhifi/AppleLoginActivity.kt`: se reescribió como formulario programático (correo, clave y código 2FA), sin WebView.
- `app/src/main/java/cl/den/descargadorhifi/MainActivity.kt`: `refrescarEstadoApple()` se llama al abrir Ajustes y en `onResume()`.
- Se eliminaron `app/src/main/python/gamdl/` y `app/src/main/python/apple_api_parche.py`.

## 9. Pendientes y riesgos

1. **Wheel sin reproducción desde el fuente.** El wheel de `app/libs/` tiene el `NEEDED libpython3.so` quitado con `patchelf`. Si se reconstruye desde el código, hay que repetir el parche. Lo correcto es corregirlo en `native/build.rs`, rama android (por ejemplo `-Wl,--as-needed`), y volver a generar el wheel con `build-wheel`.
2. **Parches de Chaquopy fuera del repo.** Los tres parches de la sección 6.2 viven en `~/chaquopy` del PC del usuario. Si se reinstala Chaquopy, hay que volver a aplicarlos.
3. **Sesión de Apple en almacenamiento compartido.** `apple-auth.json` queda en `/storage/emulated/0/Music/...`. Cualquier app con permiso de almacenamiento puede leerlo. Pendiente: moverlo al almacenamiento privado de la app.
4. **Fuente del código de gamdl.** El zip que se subió (`gamdl-5.x`) es el mismo código de gamdl 5.0 de PyPI, pero sin los submódulos (`native/vendor/apple-auth` y `vendor/kotone`) ni `src/gamdl/_vendor/`. Solo con ese zip no se puede construir.
5. **Pruebas.** Falta probar: descarga AAC, Atmos, un álbum con varias pistas, sesión que expira, y el texto del error cuando no hay suscripción.
6. **Mensajes del antiguo flujo.** La pantalla de la cola sigue mostrando mensajes de `mp4decrypt` cuando falla una descarga; conviene actualizarlos a los de gamdl 5.0.
7. **Pendientes previos de la app (aplazados por el usuario):** «De cero» en `Cola.kt` y reintentos de `-1002`.

## 10. Notas de trabajo

- Los commits y pushes se hicieron solo cuando el usuario los pidió.
- No se delegan tareas de GitHub al usuario: se hacen desde el entorno de trabajo.
- Antes de decir que algo está completo, se verifica (lectura de la salida, `nm`/`readelf`, comparación de archivos).
- Los archivos `descargador-hifi-2-listo.zip`, `descargador-hifi-2-listo/` e `i_compilar_descargador.py` que aparecen sin seguimiento en el PC del usuario no los creó este trabajo y no se versionaron.
- El archivo `gradle.properties.respaldo` que quedó en el PC del usuario es una copia local del cambio de Android Studio. Puede borrarse.

## 11. Historial de errores resueltos (resumen)

| Error | Causa | Solución |
|---|---|---|
| `rustup: No such file or directory` | `PATH` sin `~/.cargo/bin` | `build-wheel.py` |
| `ln: File exists` (`libpython.so`) | Dos nombres al mismo enlace | Condición `not exists` |
| `NDK llvm-ar does not exist` | NDK de Windows desde WSL | NDK Linux r30 |
| `undefined symbol PyDict_GetItemWithError` | Forwarder `libpython3.so` sin símbolos | `cargo:rustc-link-lib=python3.12` |
| `undefined symbol __cxa_rethrow` | Falta `c++abi` | `static=c++abi` |
| `dlopen ... libpython3.so not found` | `NEEDED` de `_native.so` | `patchelf --remove-needed` |
| `The bundled Apple Account client is unavailable` | Error genérico que oculta el `dlopen` | `_diagnostico_nativo()` |
| `'module' object is not callable` | `from gamdl.cli import main` traía el módulo | `from gamdl.cli.main import main` |
| Ajustes dice «No hay sesión» tras el login | Estado calculado una vez al abrir | `refrescarEstadoApple()` en `onResume()` |
| Gradle JVM 25 incompatible | JDK del sistema | Usar JVM 21 |
| `git` bloqueado (`HEAD.lock`) | Lock dejado por un commit anterior | Borrar el lock con permiso del usuario |
