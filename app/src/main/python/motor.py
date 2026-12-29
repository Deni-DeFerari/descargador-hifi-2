"""Motor de descargas para Android (Chaquopy).

TIDAL y Qobuz van por tidaler / qobuz-cli. Apple Music va por gamdl 5.x (con Widevine + mp4decrypt).
Cada descarga es un "trabajo" en su propio hilo (hasta 5 a la vez), se guarda en
DescargasHiFi/pendientes/<id>, se valida contra la calidad de origen y se importa a la
Biblioteca; después su carpeta se borra.
"""
import builtins
import collections
import contextlib
import getpass as _getpass_mod
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import traceback
import unicodedata
import warnings

warnings.simplefilter("ignore", ResourceWarning)

RUTA_MUSICA = "/storage/emulated/0/Music/DescargasHiFi"
RUTA_PENDIENTES = RUTA_MUSICA + "/pendientes"
RUTA_BIBLIOTECA = "/storage/emulated/0/Download/Musica/Biblioteca"
MAX_SALIDA = 3000
EXT_AUDIO = {".flac", ".m4a", ".mp4", ".mp3", ".wav", ".aif", ".aiff", ".dsf", ".dff", ".wv", ".ape", ".ogg", ".opus"}
PLANTILLA_QOBUZ = "{albumartist}/{album} ({year})/%{?is_multidisc,Disc {media_number}/|}{tracknumber}. {tracktitle}.{ext}"

os.environ.setdefault("NO_COLOR", "1")
os.environ.setdefault("TERM", "dumb")
if not os.environ.get("HOME"):
    os.environ["HOME"] = os.path.dirname(os.path.abspath(__file__))

_FFMPEG_PATH = ""


# ---------------------------------------------------------------- AES fallback (tidaler)
def _asegurar_aes():
    """tidaler importa AES de pycryptodome. En Android no hay wheel nativo.
    Reemplazo con pyaes (pure Python) solo para AES-CTR y AES-CBC, que es lo que usa tidaler."""
    import types
    try:
        from Crypto.Cipher import AES  # noqa: F401
        from Crypto.Util import Counter  # noqa: F401
        return
    except (ImportError, OSError):
        for nombre in [m for m in sys.modules if m == "Crypto" or m.startswith("Crypto.")]:
            del sys.modules[nombre]
    import pyaes
    MODE_CBC, MODE_CTR = 2, 6

    class _Cifrador:
        def __init__(self, key, mode, iv=None, counter=None):
            if mode == MODE_CBC:
                self._modo = pyaes.AESModeOfOperationCBC(key, iv=iv)
                self._bloques = True
            elif mode == MODE_CTR:
                self._modo = pyaes.AESModeOfOperationCTR(key, counter=pyaes.Counter(initial_value=counter))
                self._bloques = False
            else:
                raise NotImplementedError(f"Modo AES {mode} no soportado")

        def decrypt(self, datos):
            if not self._bloques:
                return self._modo.decrypt(datos)
            return b"".join(self._modo.decrypt(datos[i:i + 16]) for i in range(0, len(datos), 16))

    def _new_counter(nbits, prefix=b"", suffix=b"", initial_value=0, **_):
        return (int.from_bytes(prefix, "big") << nbits) | initial_value

    crypto, cipher, aes, util, counter = (types.ModuleType(n) for n in (
        "Crypto", "Crypto.Cipher", "Crypto.Cipher.AES", "Crypto.Util", "Crypto.Util.Counter"))
    aes.new, aes.MODE_CBC, aes.MODE_CTR, aes.block_size = _Cifrador, MODE_CBC, MODE_CTR, 16
    counter.new = _new_counter
    cipher.AES, util.Counter, crypto.Cipher, crypto.Util = aes, counter, cipher, util
    for m in (crypto, cipher, aes, util, counter):
        sys.modules[m.__name__] = m


_asegurar_aes()


# ---------------------------------------------------------------- Salida por hilo
_LOCAL = threading.local()


class _SalidaPorHilo:
    def __init__(self, original):
        self._original = original

    def _destino(self):
        b = getattr(_LOCAL, "buffer", None)
        return b if b is not None else self._original

    def write(self, s):
        d = self._destino()
        return d.write(s) if d is not None else len(s)

    def flush(self):
        d = self._destino()
        if d is not None and hasattr(d, "flush"):
            d.flush()

    def isatty(self):
        return False

    @property
    def encoding(self):
        return "utf-8"

    def __getattr__(self, nombre):
        return getattr(self._original, nombre)


if not isinstance(sys.stdout, _SalidaPorHilo):
    sys.stdout = _SalidaPorHilo(sys.stdout)
    sys.stderr = _SalidaPorHilo(sys.stderr)


def _capturar(funcion):
    buffer = io.StringIO()
    anterior = getattr(_LOCAL, "buffer", None)
    _LOCAL.buffer = buffer
    ok = False
    try:
        ok = funcion() is not False
    except SystemExit as e:
        ok = e.code in (0, None)
    except BaseException as e:
        buffer.write(f"\n{type(e).__name__}: {e}\n")
        buffer.write(traceback.format_exc(limit=3))
    finally:
        _LOCAL.buffer = anterior
    return ok, buffer.getvalue().strip()[-MAX_SALIDA:]


_BORDES = re.compile(r"[─-╿]")
_ERROR = re.compile(r"^\s*(Error\b|✗)", re.M)
_RUIDO = re.compile(
    r"Task was destroyed|Task exception was never retrieved|<Task |_staggered\.py|cb=\[|"
    r"/data/data/|ResourceWarning|tracemalloc|Unclosed (client session|connector)|"
    r"client_session:|connector:|connections:|^\s*(Traceback|File \"|\^+$)"
)


def _sin_claves(texto):
    return re.sub(r"(https?://[^\s?'\"]+)\?[^\s'\"]+", r"\1", str(texto))


def _limpiar(texto):
    lineas = [" ".join(_BORDES.sub(" ", l).split()) for l in _sin_claves(texto).splitlines()]
    lineas = [l for l in lineas if not _RUIDO.search(l)]
    errores = [l for l in lineas if _ERROR.search(l) or "Error" in l or "error" in l]
    if errores:
        lineas = errores + [""] + [l for l in lineas if l not in errores]
    salida = []
    for l in lineas:
        if l or (salida and salida[-1]):
            salida.append(l)
    return "\n".join(salida).strip()


def _formatear(ok, texto):
    texto = _limpiar(texto)
    ok = ok and not _ERROR.search(texto)
    return ("✅ Completado" if ok else "❌ Error") + (f":\n{texto}" if texto else "")


def _json(**datos):
    return json.dumps(datos, ensure_ascii=False)


# ---------------------------------------------------------------- FFmpeg
def _entorno_ffmpeg(ruta_ffmpeg):
    carpeta = os.path.dirname(ruta_ffmpeg)
    actual = os.environ.get("LD_LIBRARY_PATH", "")
    if carpeta not in actual.split(":"):
        os.environ["LD_LIBRARY_PATH"] = carpeta + (":" + actual if actual else "")


def probar_ffmpeg(ruta_ffmpeg):
    if not os.path.isfile(ruta_ffmpeg):
        return "❌ Error: No se encontró libffmpeg.so en la ruta especificada."
    _entorno_ffmpeg(ruta_ffmpeg)
    if not os.path.isfile(os.path.join(os.path.dirname(ruta_ffmpeg), "libc++_shared.so")):
        return "❌ Falta libc++_shared.so junto a libffmpeg.so (jniLibs/arm64-v8a)."
    try:
        r = subprocess.run([ruta_ffmpeg, "-version"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            return f"✅ ¡FFmpeg está operativo!\n\n{r.stdout.splitlines()[0]}"
        return f"❌ Falló la ejecución de FFmpeg:\n{r.stderr}"
    except Exception as e:
        return f"❌ Error al ejecutar FFmpeg (¿Arquitectura incorrecta?):\n{e}"


def configurar_herramientas(ffmpeg_path):
    global _FFMPEG_PATH
    _FFMPEG_PATH = ffmpeg_path
    _entorno_ffmpeg(ffmpeg_path)

    def _config():
        from tidaler.config import Settings
        settings = Settings()
        for clave, valor in (
            ("path_binary_ffmpeg", ffmpeg_path),
            ("extract_flac", "True"),
            ("quality_audio", "HI_RES_LOSSLESS"),
        ):
            settings.set_option(clave, valor)
        settings.save()

    ok, texto = _capturar(_config)
    return "Herramientas configuradas con FFmpeg." if ok else _formatear(ok, texto)


# ---------------------------------------------------------------- Login TIDAL
_tidal_pendiente = None


def _cargar_sesion_tidal(tidal):
    tidal.is_pkce = True
    if not tidal.read(tidal.file_path) or not getattr(tidal.data, "access_token", None):
        tidal.token_from_storage = False
        return False, "No hay sesión guardada de TIDAL. Haz login en Ajustes."
    tidal.token_from_storage = True
    d = tidal.data
    try:
        ok = tidal.session.load_oauth_session(d.token_type, d.access_token, d.refresh_token, d.expiry_time, is_pkce=True)
    except Exception as e:
        codigo = getattr(getattr(e, "response", None), "status_code", None)
        if codigo in (400, 401, 403):
            return False, f"TIDAL rechazó la sesión guardada ({codigo}: expiró o se cerró). Vuelve a hacer login en Ajustes."
        return False, (f"No se pudo conectar con TIDAL ({type(e).__name__}). Revisa la conexión: "
                       "la sesión guardada se conserva.")
    if not ok:
        return False, "TIDAL rechazó la sesión guardada (expiró o se cerró). Vuelve a hacer login en Ajustes."
    if tidal.session.access_token and tidal.session.access_token != d.access_token:
        with contextlib.suppress(Exception):
            tidal.token_persist()
    return True, ""


def login_tidal(url_oops=""):
    url_oops = (url_oops or "").strip()

    def _paso():
        global _tidal_pendiente
        from tidaler.config import Settings, Tidal

        if "code=" not in url_oops:
            tidal = Tidal(Settings())
            if _cargar_sesion_tidal(tidal)[0]:
                _tidal_pendiente = None
                return "Ya tienes una sesión válida en TIDAL."
            _tidal_pendiente = tidal
            return (
                "1. Abre este enlace e inicia sesión en TIDAL:\n\n"
                f"{tidal.session.pkce_login_url()}\n\n"
                "2. Te llevará a una página 'Oops'. Copia la URL completa de esa página, "
                "pégala en el campo de token y vuelve a pulsar 'Login en TIDAL'."
            )

        if _tidal_pendiente is None:
            raise RuntimeError("Primero pulsa 'Login en TIDAL' con el campo vacío para obtener el enlace.")
        tidal = _tidal_pendiente
        token = tidal.session.pkce_get_auth_token(url_oops)
        tidal.session.process_auth_token(token, is_pkce_token=True)
        if not tidal.login_finalize():
            raise RuntimeError("TIDAL no aceptó el login. Repite el paso 1.")
        _tidal_pendiente = None
        return "Login en TIDAL correcto. Token guardado."

    mensaje = {}
    ok, texto = _capturar(lambda: mensaje.setdefault("m", _paso()))
    return mensaje["m"] if ok and "m" in mensaje else _formatear(ok, texto)


def _tidal_conectado():
    from tidaler.config import Settings, Tidal
    r = {}
    _capturar(lambda: r.setdefault("r", _cargar_sesion_tidal(Tidal(Settings()))))
    return r.get("r", (False, "No se pudo revisar la sesión de TIDAL."))


# ---------------------------------------------------------------- Login Qobuz
_QOBUZ_LISTO = False
_LOCK_QOBUZ = threading.Lock()


def _preparar_qobuz():
    global _QOBUZ_LISTO
    with _LOCK_QOBUZ:
        if _QOBUZ_LISTO:
            return
        import aiohttp
        import qobuz_cli.media.downloader as d
        propio = threading.local()

        async def get_connection_pool(max_workers=8):
            s = getattr(propio, "pool", None)
            if s is not None and not s.closed:
                return s
            conector = aiohttp.TCPConnector(limit=max_workers * 2, limit_per_host=max_workers, ttl_dns_cache=600,
                                            keepalive_timeout=30, enable_cleanup_closed=True, force_close=False)
            s = aiohttp.ClientSession(connector=conector,
                                      timeout=aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=90),
                                      headers={"Accept-Encoding": "gzip, deflate, br"})
            propio.pool = s
            return s

        async def close_connection_pool():
            s = getattr(propio, "pool", None)
            if s is not None and not s.closed:
                await s.close()
            propio.pool = None

        class _CandadoEntreHilos:
            def __init__(self):
                self._candado = threading.Lock()

            async def __aenter__(self):
                self._candado.acquire()

            async def __aexit__(self, *_):
                self._candado.release()

        d.get_connection_pool = get_connection_pool
        d.close_connection_pool = close_connection_pool
        d.Downloader._chunk_lock = _CandadoEntreHilos()
        _QOBUZ_LISTO = True


def login_qobuz(token):
    token = (token or "").strip()
    if not token:
        return "❌ Pega tu token de Qobuz en el campo de token antes de pulsar 'Login en QOBUZ'."
    _preparar_qobuz()
    from qobuz_cli.cli.app import app
    ok, texto = _capturar(lambda: app(args=["init", "--force", token], prog_name="qobuz-cli", standalone_mode=False))
    return _formatear(ok, texto)


# ---------------------------------------------------------------- Apple Music (gamdl)
_APPLE_LOCK = threading.Lock()


def _gamdl_home():
    """HOME escribible para gamdl. En Android __file__ está en una ruta de solo lectura."""
    home = os.path.join(RUTA_MUSICA, ".gamdl_home")
    os.makedirs(os.path.join(home, ".gamdl"), exist_ok=True)
    os.environ["HOME"] = home
    return home


def _apple_auth_file():
    return os.path.join(_gamdl_home(), ".gamdl", "apple-auth.json")


def _apple_config_file():
    return os.path.join(_gamdl_home(), ".gamdl", "config.json")


def _apple_conectado():
    p = _apple_auth_file()
    if not os.path.isfile(p) or os.path.getsize(p) == 0:
        return False, "No hay sesión de Apple Music. Inicia sesión con 'gamdl auth' en Ajustes."
    return True, ""


def login_apple_estado():
    ok, motivo = _apple_conectado()
    return "✅ Sesión de Apple Music activa." if ok else f"❌ {motivo}"


def _ruta_mp4decrypt():
    """Busca libmp4decrypt.so junto a libffmpeg.so, lo copia a un directorio escribible como
    'mp4decrypt' (con +x) y agrega ese directorio a PATH. Así gamdl lo encuentra por nombre.
    Devuelve la ruta al binario o '' si no existe."""
    base = os.path.dirname(_FFMPEG_PATH) if _FFMPEG_PATH else ""
    if not base:
        return ""
    source = None
    for nombre in ("libmp4decrypt.so", "mp4decrypt"):
        p = os.path.join(base, nombre)
        if os.path.isfile(p):
            source = p
            break
    if not source:
        return ""

    bin_dir = os.path.join(_gamdl_home(), "bin")
    try:
        os.makedirs(bin_dir, exist_ok=True)
    except OSError:
        bin_dir = base
    target = os.path.join(bin_dir, "mp4decrypt")

    try:
        need_copy = True
        if os.path.isfile(target):
            try:
                if (os.path.getsize(target) == os.path.getsize(source)
                        and os.path.getmtime(target) >= os.path.getmtime(source)):
                    need_copy = False
            except OSError:
                need_copy = True
        if need_copy:
            shutil.copy2(source, target)
            os.chmod(target, 0o755)
    except (OSError, shutil.Error):
        target = source
        try:
            if not os.access(target, os.X_OK):
                os.chmod(target, 0o755)
        except OSError:
            pass

    for var, dirs in (("PATH", bin_dir), ("LD_LIBRARY_PATH", base)):
        if not dirs:
            continue
        actual = os.environ.get(var, "")
        if dirs not in actual.split(":"):
            os.environ[var] = dirs + (":" + actual if actual else "")
    return target


def _escribir_config_apple(output_path, mp4decrypt_path):
    """Mezcla config.json de gamdl con nuestros valores."""
    ruta = _apple_config_file()
    actual = {}
    if os.path.isfile(ruta):
        try:
            with open(ruta, encoding="utf-8") as f:
                actual = json.load(f) or {}
        except (OSError, ValueError):
            actual = {}
    actual.update({
        "output_path": output_path,
        "song_codec_priority": ["alac", "atmos", "aac"],
        "mp4decrypt_path": mp4decrypt_path,
        "overwrite": True,
    })
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(actual, f, ensure_ascii=False, indent=2)


def _origen_apple(url):
    """Cuenta pistas vía iTunes Lookup API (gratis, sin auth). No da calidad por pista."""
    import urllib.request
    m_album = re.search(r"/album/[^/?#]+/(\d+)", url)
    m_song = re.search(r"/song/[^/?#]+/(\d+)", url)
    if not m_album and not m_song:
        return {"error": "URL de Apple Music no reconocida (esperaba /album/…/ID o /song/…/ID)."}

    def _lookup(q):
        with urllib.request.urlopen(f"https://itunes.apple.com/lookup?{q}", timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))

    try:
        if m_album:
            aid = m_album.group(1)
        else:
            sid = m_song.group(1)
            t = (_lookup(f"id={sid}").get("results") or [{}])[0]
            aid = t.get("collectionId")
            if not aid:
                return {"error": "No se pudo obtener el álbum de la canción."}
        data = _lookup(f"id={aid}&entity=song")
    except Exception as e:
        return {"error": f"iTunes API: {e}"}

    pistas = [t for t in data.get("results", []) if t.get("wrapperType") == "track"]
    if not pistas:
        return {"error": "El álbum no tiene pistas visibles en iTunes."}
    portada = next((t.get("artworkUrl100", "") for t in data.get("results", [])
                    if t.get("wrapperType") == "collection"), "")
    return {
        "total": len(pistas),
        "pistas": [{
            "disco": int(t.get("discNumber", 1) or 1),
            "pista": int(t.get("trackNumber", 0) or 0),
            "titulo": t.get("trackName", ""),
            "bits": 0, "hz": 0, "atmos": False,
        } for t in pistas],
        "entrega": "ALAC (lossless) vía gamdl",
        "restricciones": [],
        "portada": portada,
    }


def _descargar_apple(id_trabajo, url, carpeta):
    """Descarga con gamdl CLI. Serializado (config + auth globales)."""
    ok, motivo = _apple_conectado()
    if not ok:
        raise RuntimeError(motivo)
    if not _FFMPEG_PATH:
        raise RuntimeError("Herramientas no configuradas todavía; reabre la app e inténtalo de nuevo.")
    mp4decrypt = _ruta_mp4decrypt()
    if not mp4decrypt:
        raise RuntimeError(
            "No se encontró libmp4decrypt.so junto a libffmpeg.so. "
            "Sin mp4decrypt, gamdl deja los .m4a vacíos (~50 kB). "
            "Verifica jniLibs/arm64-v8a/libmp4decrypt.so y libc++_shared.so."
        )
    _escribir_config_apple(carpeta, mp4decrypt)
    with _APPLE_LOCK:
        from gamdl.cli import app as gamdl_app
        # No se pasa --no-exceptions: queremos ver los errores por pista.
        args = ["rip", url, "--output-path", carpeta]
        return gamdl_app(args=args, prog_name="gamdl", standalone_mode=False)


def _tiene_audio_real(ruta):
    """True solo si el archivo tiene pista de audio con duración y bitrate reales.
    Un .m4a vacío de ~54 kB con etiquetas y portada devuelve False."""
    try:
        if os.path.getsize(ruta) < 300 * 1024:
            return False
        from mutagen import File as MFile
        f = MFile(ruta)
        if f is None or getattr(f, "info", None) is None:
            return False
        info = f.info
        dur = float(getattr(info, "length", 0) or 0)
        br = int(getattr(info, "bitrate", 0) or 0)
        sr = int(getattr(info, "sample_rate", 0) or 0)
        return dur > 1.0 and (br > 0 or sr > 0)
    except Exception:
        return False


# ---------------------------------------------------------------- gamdl auth interactivo
_APPLE_AUTH_LOCK = threading.Lock()
_APPLE_AUTH = {
    "hilo": None,
    "evento_pregunta": threading.Event(),
    "evento_respuesta": threading.Event(),
    "pregunta": "",
    "oculto": False,
    "respuesta": None,
    "terminado": False,
    "ok": False,
    "salida": "",
    "error": "",
}


def _apple_pedir_entrada(prompt="", oculto=False):
    """gamdl auth llama aquí cuando necesita un dato. Bloquea el hilo hasta que Kotlin responda."""
    texto = re.sub(r"\[/?[^\]]+\]", "", str(prompt or "")).strip()
    _APPLE_AUTH["pregunta"] = texto
    _APPLE_AUTH["oculto"] = bool(oculto)
    _APPLE_AUTH["respuesta"] = None
    _APPLE_AUTH["evento_respuesta"].clear()
    _APPLE_AUTH["evento_pregunta"].set()
    if not _APPLE_AUTH["evento_respuesta"].wait(timeout=300):
        raise EOFError("Tiempo agotado esperando respuesta de Apple Music.")
    r = _APPLE_AUTH["respuesta"]
    if r is None:
        raise EOFError("Login de Apple Music cancelado.")
    return r


class _StdinInteractivoApple(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True

    def readline(self, *args, **kwargs):
        return _apple_pedir_entrada("", False) + "\n"


def _hilo_gamdl_auth():
    originales = {}
    stdin_orig = sys.stdin
    _ct = None
    try:
        _gamdl_home()
        import click
        import click.termui as _ct_mod
        _ct = _ct_mod
        import typer

        originales["input"] = builtins.input
        originales["getpass"] = _getpass_mod.getpass
        originales["click_prompt"] = getattr(click, "prompt", None)
        originales["click_confirm"] = getattr(click, "confirm", None)
        originales["typer_prompt"] = getattr(typer, "prompt", None)
        originales["ct_visible"] = getattr(_ct, "visible_prompt_func", None)
        originales["ct_hidden"] = getattr(_ct, "hidden_prompt_func", None)

        builtins.input = lambda prompt="": _apple_pedir_entrada(prompt, False)
        _getpass_mod.getpass = lambda prompt="", stream=None: _apple_pedir_entrada(prompt, True)

        if originales["click_prompt"] is not None:
            click.prompt = lambda text, default=None, hide_input=False, **kw: _apple_pedir_entrada(text, hide_input)
        if originales["click_confirm"] is not None:
            click.confirm = lambda text, default=False, **kw: _apple_pedir_entrada(text, False).lower().startswith(("s", "y"))
        if originales["typer_prompt"] is not None:
            typer.prompt = lambda text, hide_input=False, **kw: _apple_pedir_entrada(text, hide_input)
        if originales["ct_visible"] is not None:
            _ct.visible_prompt_func = lambda prompt="": _apple_pedir_entrada(prompt, False)
        if originales["ct_hidden"] is not None:
            _ct.hidden_prompt_func = lambda prompt="": _apple_pedir_entrada(prompt, True)

        sys.stdin = _StdinInteractivoApple()

        try:
            from rich.prompt import Prompt as _RichPrompt
            originales["rich_ask"] = _RichPrompt.ask
            _RichPrompt.ask = classmethod(
                lambda cls, prompt="", password=False, **kw: _apple_pedir_entrada(prompt, password)
            )
        except Exception:
            pass

        from gamdl.cli import app as gamdl_app
        ok, texto = _capturar(lambda: gamdl_app(args=["auth"], prog_name="gamdl", standalone_mode=False))
        _APPLE_AUTH["ok"] = ok and bool(os.path.isfile(_apple_auth_file()) and os.path.getsize(_apple_auth_file()) > 0)
        _APPLE_AUTH["salida"] = _limpiar(texto)
    except BaseException as e:
        _APPLE_AUTH["ok"] = False
        _APPLE_AUTH["error"] = f"{type(e).__name__}: {e}"
    finally:
        if "input" in originales:
            builtins.input = originales["input"]
        if "getpass" in originales:
            _getpass_mod.getpass = originales["getpass"]
        if "click_prompt" in originales and originales["click_prompt"] is not None:
            import click
            click.prompt = originales["click_prompt"]
        if "click_confirm" in originales and originales["click_confirm"] is not None:
            import click
            click.confirm = originales["click_confirm"]
        if "typer_prompt" in originales and originales["typer_prompt"] is not None:
            import typer
            typer.prompt = originales["typer_prompt"]
        if _ct is not None:
            if "ct_visible" in originales and originales["ct_visible"] is not None:
                _ct.visible_prompt_func = originales["ct_visible"]
            if "ct_hidden" in originales and originales["ct_hidden"] is not None:
                _ct.hidden_prompt_func = originales["ct_hidden"]
        try:
            if "rich_ask" in originales:
                from rich.prompt import Prompt as _RichPrompt
                _RichPrompt.ask = originales["rich_ask"]
        except Exception:
            pass
        sys.stdin = stdin_orig
        _APPLE_AUTH["terminado"] = True
        _APPLE_AUTH["evento_pregunta"].set()


def login_apple_auth(texto=""):
    """Login paso a paso con gamdl auth dentro del proceso.
    - texto="" inicia (o avisa si ya hay sesión).
    - Cada llamada siguiente envía la respuesta al prompt anterior y devuelve el siguiente prompt
      o el resultado final en JSON: {"ok", "pregunta", "oculto", "mensaje"}."""
    crudo = "" if texto is None else str(texto)
    with _APPLE_AUTH_LOCK:
        if _APPLE_AUTH["hilo"] is None or _APPLE_AUTH["terminado"]:
            if crudo == "":
                ok_ses, _ = _apple_conectado()
                if ok_ses:
                    return _json(ok=True, pregunta="", oculto=False,
                                 mensaje="✅ Ya tienes una sesión válida en Apple Music.")
            _APPLE_AUTH.update({
                "terminado": False, "ok": False, "pregunta": "", "oculto": False,
                "respuesta": None, "salida": "", "error": "",
            })
            _APPLE_AUTH["evento_pregunta"].clear()
            _APPLE_AUTH["evento_respuesta"].clear()
            h = threading.Thread(target=_hilo_gamdl_auth, daemon=True)
            _APPLE_AUTH["hilo"] = h
            h.start()
        else:
            _APPLE_AUTH["respuesta"] = crudo
            _APPLE_AUTH["evento_pregunta"].clear()
            _APPLE_AUTH["evento_respuesta"].set()

        _APPLE_AUTH["evento_pregunta"].wait(timeout=120)

        if not _APPLE_AUTH["terminado"]:
            return _json(ok=False, pregunta=_APPLE_AUTH["pregunta"],
                         oculto=_APPLE_AUTH["oculto"], mensaje=_APPLE_AUTH["pregunta"])

        ok_final = bool(_APPLE_AUTH["ok"])
        _APPLE_AUTH["hilo"] = None
        if ok_final:
            return _json(ok=True, pregunta="", oculto=False,
                         mensaje="✅ Login en Apple Music correcto. Sesión guardada en apple-auth.json.")
        detalle = _APPLE_AUTH["error"] or _APPLE_AUTH["salida"] or "gamdl auth no completó el login."
        return _json(ok=False, pregunta="", oculto=False,
                     mensaje="❌ No se pudo iniciar sesión en Apple Music:\n" + detalle)


def cancelar_login_apple():
    with _APPLE_AUTH_LOCK:
        if _APPLE_AUTH.get("hilo") is not None and not _APPLE_AUTH.get("terminado"):
            _APPLE_AUTH["respuesta"] = None
            _APPLE_AUTH["evento_pregunta"].clear()
            _APPLE_AUTH["evento_respuesta"].set()
            return "Cancelado."
    return "No hay login en curso."


# ---------------------------------------------------------------- Trabajos
_LOCK_CWD = threading.Lock()
_DISCO = re.compile(r"^(?:cd|disc|disco|disk)\s*\d+$", re.I)
_URL = re.compile(r"https?://[^\s\"'<>]*(?:tidal\.com|qobuz\.com|music\.apple\.com)[^\s\"'<>]*", re.I)

_ESTADO = {}
_LOCK_ESTADO = threading.Lock()


def servicio_de(url):
    u = (url or "").lower()
    if "tidal.com" in u:        return "tidal"
    if "qobuz.com" in u:        return "qobuz"
    if "music.apple.com" in u:  return "apple"
    return ""


def normalizar_url(texto):
    m = _URL.search(texto or "")
    if not m:
        return ""
    url = m.group(0).rstrip(".,;:!?)]}»")
    url = url.split("#", 1)[0]
    if "music.apple.com" in url.lower():
        if "/library/" in url.lower():
            return ""
        cancion = re.search(r"[?&]i=(\d+)", url)
        url = url.split("?", 1)[0]
        if cancion:
            url = f"{url}?i={cancion.group(1)}"
    else:
        url = url.split("?", 1)[0]
    if url.endswith("/u"):
        url = url[:-2]
    return url.rstrip("/")


def _carpeta_trabajo(id_trabajo):
    return os.path.join(RUTA_PENDIENTES, id_trabajo)


def _ficha(id_trabajo):
    return os.path.join(RUTA_PENDIENTES, id_trabajo + ".json")


def _guardar_ficha(id_trabajo, ficha):
    temporal = _ficha(id_trabajo) + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(ficha, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporal, _ficha(id_trabajo))


def _preparar_pendientes():
    os.makedirs(RUTA_PENDIENTES, exist_ok=True)
    nomedia = os.path.join(RUTA_PENDIENTES, ".nomedia")
    if not os.path.exists(nomedia):
        open(nomedia, "w").close()


def _archivos_audio(carpeta):
    for raiz, dirs, archivos in os.walk(carpeta):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for a in archivos:
            if os.path.splitext(a)[1].lower() in EXT_AUDIO:
                yield os.path.join(raiz, a)


def _carpeta_album(archivos, raiz):
    dirs = set()
    for a in archivos:
        d = os.path.dirname(a)
        dirs.add(os.path.dirname(d) if _DISCO.match(os.path.basename(d)) else d)
    return dirs.pop() if len(dirs) == 1 else os.path.commonpath(list(dirs) + [raiz])


def _fase(id_trabajo, **cambios):
    with _LOCK_ESTADO:
        _ESTADO.setdefault(id_trabajo, {}).update(cambios)


def _cancelado(id_trabajo):
    return _ESTADO.get(id_trabajo, {}).get("cancelado", False)


def progreso(id_trabajo):
    e = dict(_ESTADO.get(id_trabajo, {}))
    carpeta = _carpeta_trabajo(id_trabajo)
    archivos = list(_archivos_audio(carpeta)) if os.path.isdir(carpeta) else []
    mb = sum(os.path.getsize(a) for a in archivos if os.path.exists(a)) / 1048576
    total = e.get("total") or 0
    hechos = len(archivos)
    pct = min(99, int(hechos * 100 / total)) if total else -1
    if e.get("fase") in ("Validando calidad", "Listo"):
        pct = 100
    return _json(fase=e.get("fase", ""), hechos=hechos, total=total, porcentaje=pct, mb=round(mb, 1))


def cancelar(id_trabajo):
    _fase(id_trabajo, cancelado=True, fase="Cancelado")
    ev = _ESTADO.get(id_trabajo, {}).get("abortar")
    if ev is not None:
        ev.set()
    descartar(id_trabajo)
    return "Descarga cancelada."


# ---------------------------------------------------------------- Origen
def _hz(valor):
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return 0
    return int(round(v * 1000)) if v < 1000 else int(v)


def _formato(bits, hz):
    if not bits or not hz:
        return "?"
    return f"{bits}/{hz / 1000:g}"


def _origen_qobuz(url):
    import asyncio
    _preparar_qobuz()
    from qobuz_cli.api.client import QobuzAPIClient
    from qobuz_cli.cli.app import CONFIG_FILE
    from qobuz_cli.storage.config_manager import ConfigManager
    from qobuz_cli.utils.path import parse_qobuz_url

    tipo_id = parse_qobuz_url(url)
    if not tipo_id or tipo_id[0] not in ("album", "track"):
        return None
    tipo, mid = tipo_id

    async def _consultar():
        config = ConfigManager(CONFIG_FILE).load_config({})
        cliente = QobuzAPIClient(config.app_id, config.secrets, 2)
        try:
            usuario = await cliente.authenticator.authenticate_with_token(config.token)
            if tipo == "album":
                meta = await cliente.fetch_album_metadata(mid)
                pistas = (meta.get("tracks") or {}).get("items") or []
            else:
                pistas = [await cliente.fetch_track_metadata(mid)]
            entrega = await cliente.fetch_track_url(str(pistas[0]["id"]), 27) if pistas else {}
            imagen = (meta if tipo == "album" else (pistas[0].get("album") or {}) if pistas else {}).get("image") or {}
            return usuario, pistas, entrega, imagen.get("large") or imagen.get("small") or ""
        finally:
            await cliente.close()

    usuario, pistas, entrega, portada = asyncio.run(_consultar())
    parametros = (usuario.get("credential") or {}).get("parameters") or {}
    return dict(
        total=len(pistas),
        pistas=[dict(disco=int(p.get("media_number") or 1), pista=int(p.get("track_number") or 0),
                     titulo=p.get("title") or "", bits=int(p.get("maximum_bit_depth") or 0),
                     hz=_hz(p.get("maximum_sampling_rate"))) for p in pistas],
        hires_cuenta=parametros.get("hires_streaming"),
        entrega=_formato(int(entrega.get("bit_depth") or 0), _hz(entrega.get("sampling_rate"))),
        restricciones=[r.get("code") for r in entrega.get("restrictions") or [] if r.get("code")],
        portada=portada,
    )


def _sesion_tidal():
    from tidaler.config import Settings, Tidal
    import tidalapi
    tidal = Tidal(Settings())
    ok, motivo = _cargar_sesion_tidal(tidal)
    if not ok:
        raise RuntimeError(motivo)
    tidal.session.audio_quality = tidalapi.Quality.hi_res_lossless
    tidal.settings.data.quality_audio = tidalapi.Quality.hi_res_lossless
    return tidal


def _pistas_tidal(url):
    from tidaler.constants import MediaType
    from tidaler.helper.tidal import get_tidal_media_id, get_tidal_media_type

    tipo = get_tidal_media_type(url)
    mid = get_tidal_media_id(url)
    tidal = _sesion_tidal()
    s = tidal.session
    sesion = dict(pkce=bool(getattr(tidal, "is_pkce", False)), calidad=str(s.audio_quality))
    if tipo == MediaType.ALBUM:
        return s.album(mid).tracks(), sesion
    if tipo == MediaType.TRACK:
        return [s.track(mid)], sesion
    return None, sesion


def _solo_atmos(pista):
    modos = [str(m) for m in getattr(pista, "audio_modes", None) or []]
    return "DOLBY_ATMOS" in modos and "STEREO" not in modos


AVISO_ATMOS = "Este enlace es de la edición Dolby Atmos; la app descarga su versión estéreo."


def _origen_tidal(url, con_calidad):
    pistas, sesion = _pistas_tidal(url)
    if pistas is None:
        return None
    datos = []
    entrega = collections.Counter()
    fallo = ""
    for t in pistas[:80]:
        d = dict(disco=int(getattr(t, "volume_num", 1) or 1), pista=int(getattr(t, "track_num", 0) or 0),
                 titulo=getattr(t, "name", "") or "", bits=0, hz=0, atmos=_solo_atmos(t))
        if con_calidad:
            try:
                st = t.get_stream()
                d.update(bits=int(st.bit_depth or 0), hz=int(st.sample_rate or 0))
                entrega[f"{st.audio_quality}"] += 1
            except Exception as e:
                fallo = fallo or _causa(e)
        datos.append(d)
    return dict(total=len(pistas), pistas=datos, sesion=sesion, fallo=fallo,
                entrega=", ".join(str(k) for k in entrega) if entrega else "")


def _origen(servicio, url, con_calidad=True):
    try:
        if servicio == "qobuz": return _origen_qobuz(url)
        if servicio == "apple": return _origen_apple(url)
        return _origen_tidal(url, con_calidad)
    except Exception as e:
        return dict(error=_sin_claves(e))


# ---------------------------------------------------------------- Validación
def _medir(ruta):
    try:
        from mutagen import File as MFile
        f = MFile(ruta)
        info = f.info if f is not None else None
        return int(getattr(info, "bits_per_sample", 0) or 0), int(getattr(info, "sample_rate", 0) or 0)
    except Exception:
        return 0, 0


def _codec_estereo(ruta):
    try:
        from mutagen import File as MFile
        f = MFile(ruta)
        if type(f).__name__ == "FLAC":
            return "FLAC"
        codec = str(getattr(getattr(f, "info", None), "codec", "") or "").lower()
        if codec.startswith("mp4a"): return "AAC"
        if codec in ("flac", "alac"): return codec.upper()
        return ""
    except Exception:
        return ""


def _num(valor):
    m = re.match(r"\s*(\d+)", str(valor or ""))
    return int(m.group(1)) if m else 0


def _validar(servicio, url, archivos, origen=None):
    atmos = {(p["disco"], p["pista"]) for p in (origen or {}).get("pistas", []) if p.get("atmos")}
    if origen is None or (servicio == "tidal" and not any(p.get("bits") for p in origen.get("pistas", []))):
        origen = _origen(servicio, url, con_calidad=True)
    atmos |= {(p["disco"], p["pista"]) for p in (origen or {}).get("pistas", []) if p.get("atmos")}
    medidas = []
    for a in archivos:
        t = _etiquetas(a)
        bits, hz = _medir(a)
        medidas.append(dict(nombre=os.path.basename(a), disco=_num(t.get("discnumber")) or 1,
                            pista=_num(t.get("tracknumber")), titulo=t.get("title", ""), bits=bits, hz=hz))
    formatos = collections.Counter(_formato(m["bits"], m["hz"]) for m in medidas)
    obtenido = ", ".join(f"{n}× {f}" if len(formatos) > 1 else f for f, n in formatos.most_common())

    if servicio == "apple":
        codecs = [_codec_estereo(a) for a in archivos]
        lossless = sum(1 for c in codecs if c in ("ALAC", "FLAC"))
        aac = sum(1 for c in codecs if c == "AAC")
        otros = len(codecs) - lossless - aac
        if lossless == len(archivos) and lossless > 0:
            return dict(estado="igual", resumen=f"✔ {lossless} pista(s) ALAC lossless ({obtenido}).", detalle="")
        if aac == len(archivos) and aac > 0:
            return dict(estado="menor", detalle="",
                        resumen=f"✖ {aac} pista(s) AAC con pérdida ({obtenido}). "
                                "Apple Music no entregó ALAC: verifica que tu suscripción tenga Lossless habilitado.")
        if otros:
            return dict(estado="sin_comparar", detalle="",
                        resumen=f"⚠ {otros} pista(s) con códec no identificado ({obtenido}).")
        return dict(estado="sin_comparar", detalle="",
                    resumen=f"⚠ Mezcla: {lossless} ALAC + {aac} AAC ({obtenido}). Revisa manualmente.")

    estereo = [(m["nombre"], c) for m, a in zip(medidas, archivos)
               if (m["disco"], m["pista"]) in atmos and (c := _codec_estereo(a))]
    if estereo:
        aac = sum(c == "AAC" for _, c in estereo)
        detalle = "\n".join(f"{n}: {c} estéreo (origen Dolby Atmos)" for n, c in estereo[:30])
        if aac:
            return dict(estado="menor", detalle=detalle,
                        resumen=f"✖ {aac} de {len(medidas)} pista(s) llegaron en AAC, con pérdida. {AVISO_ATMOS}")
        if len(medidas) >= (origen or {}).get("total", 0):
            return dict(estado="sin_comparar", detalle=detalle,
                        resumen=f"⚠ {AVISO_ATMOS} Llegó sin pérdida ({obtenido}). Impórtala si te sirve.")

    if not origen or origen.get("error") or not origen.get("pistas"):
        if origen is not None:
            return dict(estado="sin_comparar", detalle="",
                        resumen=f"⚠ Descargado en {obtenido}, sin validar: {origen.get('error') or 'el servicio no entregó la lista de pistas'}."
                                " Pulsa Validar para reintentar.")
        return dict(estado="sin_datos", detalle="",
                    resumen=f"Descargado en {obtenido}. Este tipo de enlace (playlist, artista o mix) no se puede comparar con el origen.")

    por_num = {(p["disco"], p["pista"]): p for p in origen["pistas"]}
    por_titulo = {_flexible(p["titulo"]): p for p in origen["pistas"]}
    menores, iguales, sin_ref = [], 0, 0
    for m in medidas:
        p = por_num.get((m["disco"], m["pista"])) or por_titulo.get(_flexible(m["titulo"]))
        if not p or not p.get("bits"):
            sin_ref += 1
            continue
        if m["bits"] < p["bits"] or m["hz"] < p["hz"]:
            menores.append(f"{m['nombre']}: {_formato(m['bits'], m['hz'])} (origen {_formato(p['bits'], p['hz'])})")
        else:
            iguales += 1

    maximo = max(((p["bits"], p["hz"]) for p in origen["pistas"] if p.get("bits")), default=(0, 0))
    faltan = max(0, origen.get("total", 0) - len(medidas))
    extra = f" Faltan {faltan} pista(s) de {origen['total']}." if faltan else ""
    if menores:
        causa = ""
        if servicio == "qobuz":
            if origen.get("hires_cuenta") is False:
                causa = " Causa: tu cuenta de Qobuz no tiene Hi-Res habilitado."
            elif origen.get("restricciones"):
                causa = f" Qobuz entrega {origen.get('entrega')} a tu cuenta; restricciones: {', '.join(origen['restricciones'])}."
            else:
                causa = f" Qobuz entrega {origen.get('entrega')} a tu cuenta."
        elif servicio == "tidal":
            ses = origen.get("sesion") or {}
            causa = (f" TIDAL informa {origen.get('entrega') or '?'};"
                     f" sesión pedida: {ses.get('calidad', '?')}, PKCE: {'sí' if ses.get('pkce') else 'no (vuelve a hacer login)'}.")
        return dict(estado="menor",
                    resumen=f"✖ {len(menores)} de {len(medidas)} pista(s) por debajo del origen "
                            f"({obtenido} frente a {_formato(*maximo)}).{causa}{extra}",
                    detalle="\n".join(menores[:30]))
    if faltan:
        return dict(estado="menor", detalle="",
                    resumen=f"✖ Faltan {faltan} de {origen['total']} pista(s); las {len(medidas)} descargadas"
                            f" {'coinciden con el origen' if iguales else 'no se pudieron comparar'} ({obtenido or '—'}).")
    if not iguales:
        nombre = "Qobuz" if servicio == "qobuz" else "TIDAL"
        if any(p.get("bits") for p in origen["pistas"]):
            motivo = f"las pistas descargadas no calzan con la lista de {nombre}"
        else:
            motivo = f"{nombre} no informó la calidad de ninguna" + (f" ({origen['fallo']})" if origen.get("fallo") else "")
        return dict(estado="sin_comparar", detalle="",
                    resumen=f"⚠ No se pudo comparar ninguna de las {len(medidas)} pista(s): {motivo}. Descargado en {obtenido}.")
    resumen = (f"✔ {iguales} pista(s) idénticas a la calidad de origen ({obtenido})."
               + (f" {sin_ref} sin referencia." if sin_ref else ""))
    return dict(estado="igual", resumen=resumen, detalle="")


# ---------------------------------------------------------------- Descarga
def _causa(e):
    resp = getattr(e, "response", None)
    if resp is None:
        resp = getattr(getattr(e, "__cause__", None), "response", None)
    if resp is not None:
        try:
            d = resp.json()
        except Exception:
            d = {}
        d = d if isinstance(d, dict) else {}
        codigo = f"{resp.status_code}" + (f"/{d['subStatus']}" if d.get("subStatus") else "")
        return f"TIDAL respondió {codigo}" + (f": {d['userMessage']}" if d.get("userMessage") else "")
    return f"{type(e).__name__}: {str(e).split(' for url')[0][:160]}"


class _RegistroTidal:
    def __init__(self):
        self._candado = threading.Lock()
        self.lineas = []

    def _anotar(self, texto):
        with self._candado:
            if texto not in self.lineas:
                self.lineas.append(texto)

    def debug(self, valor): pass

    def info(self, valor):
        if not str(valor).startswith(("Downloaded item", "Finished list")):
            self._anotar(str(valor))

    def error(self, valor): self._anotar(f"✗ {valor}")

    warning = critical = error

    def exception(self, valor):
        e = sys.exc_info()[1]
        self._anotar(f"✗ {valor}" + (f" {_causa(e)}" if e is not None else ""))


def _descargar_tidal(url, carpeta, abortar):
    from types import SimpleNamespace
    from rich.progress import Progress
    from tidaler import cli
    from tidaler.config import HandlingApp, Settings
    from tidaler.constants import CTX_TIDAL
    from tidaler.download import Download

    settings = Settings()
    tidal = _sesion_tidal()
    handling = HandlingApp()
    progreso_rich = Progress(auto_refresh=False)
    registro = _RegistroTidal()
    dl = Download(
        tidal_obj=tidal, skip_existing=False, path_base=carpeta,
        fn_logger=registro, progress=progreso_rich,
        progress_overall=Progress(auto_refresh=False),
        event_abort=abortar, event_run=handling.event_run,
    )
    try:
        return cli._process_url(dl, SimpleNamespace(obj={CTX_TIDAL: tidal}), handling, url, 0, 0)
    finally:
        print("\n".join(registro.lineas))


def _descargar_qobuz(id_trabajo, url):
    _preparar_qobuz()
    from qobuz_cli.cli.app import app
    with _LOCK_CWD:
        if os.getcwd() != RUTA_MUSICA:
            os.chdir(RUTA_MUSICA)
    plantilla = f"pendientes/{id_trabajo}/{PLANTILLA_QOBUZ}"
    args = ["download", "-q", "4", "--no-archive", "--embed-art", "--og-cover", "-o", plantilla, url]
    return app(args=args, prog_name="qobuz-cli", standalone_mode=False)


def descargar(id_trabajo, url):
    url = normalizar_url(url)
    servicio = servicio_de(url)
    if not servicio:
        return _json(ok=False, mensaje="No encontré un enlace de TIDAL, Qobuz o Apple Music (o es de /library/, no soportado).")
    try:
        _preparar_pendientes()
    except OSError as e:
        return _json(ok=False, mensaje=f"No se puede escribir en {RUTA_MUSICA}: {e}. Revisa el permiso de acceso a archivos.")
    carpeta = _carpeta_trabajo(id_trabajo)
    shutil.rmtree(carpeta, ignore_errors=True)
    os.makedirs(carpeta, exist_ok=True)
    abortar = threading.Event()
    _fase(id_trabajo, fase="Consultando el origen", total=0, cancelado=False, abortar=abortar)

    if servicio == "tidal":
        conectado, motivo = _tidal_conectado()
        if not conectado:
            shutil.rmtree(carpeta, ignore_errors=True)
            return _json(ok=False, mensaje=motivo)
    elif servicio == "apple":
        conectado, motivo = _apple_conectado()
        if not conectado:
            shutil.rmtree(carpeta, ignore_errors=True)
            return _json(ok=False, mensaje=motivo)

    origen = _origen(servicio, url, con_calidad=False)
    _fase(id_trabajo, fase="Descargando", total=(origen or {}).get("total", 0))
    if _cancelado(id_trabajo):
        return _json(ok=False, cancelado=True, mensaje="Cancelada.")

    if servicio == "tidal":
        ok, texto = _capturar(lambda: _descargar_tidal(url, carpeta, abortar))
    elif servicio == "apple":
        ok, texto = _capturar(lambda: _descargar_apple(id_trabajo, url, carpeta))
    else:
        ok, texto = _capturar(lambda: _descargar_qobuz(id_trabajo, url))
    texto = _limpiar(texto)

    if _cancelado(id_trabajo):
        descartar(id_trabajo)
        return _json(ok=False, cancelado=True, mensaje="Cancelada.")

    archivos = sorted(_archivos_audio(carpeta))
    if archivos:
        reales = [a for a in archivos if _tiene_audio_real(a)]
        vacios = [a for a in archivos if a not in reales]
        for a in vacios:
            with contextlib.suppress(OSError):
                os.remove(a)
        archivos = reales
        if vacios:
            texto = (texto + f"\nDescartados {len(vacios)} archivo(s) sin audio real.").strip()

    if not archivos:
        shutil.rmtree(carpeta, ignore_errors=True)
        _fase(id_trabajo, fase="Error")
        mensaje = texto or "No se descargó ninguna canción con audio real."
        if servicio == "apple":
            mensaje = (
                "Apple Music no entregó ninguna pista con audio utilizable.\n"
                "Causas típicas: mp4decrypt no ejecutado, Widevine rechazado, "
                "álbum no disponible en tu cuenta/región, o códec pedido no disponible.\n\n"
                + mensaje
            )
        if any(p.get("atmos") for p in (origen or {}).get("pistas") or []):
            mensaje = f"{AVISO_ATMOS}\n\n{mensaje}"
        return _json(ok=False, mensaje=mensaje)

    _fase(id_trabajo, fase="Revisando portadas")
    incrustadas, sin_portada = _asegurar_portadas(carpeta, (origen or {}).get("portada") or "")

    _fase(id_trabajo, fase="Validando calidad")
    validacion = _validar(servicio, url, archivos, origen)
    if incrustadas:
        validacion["detalle"] = (validacion.get("detalle") or "") + f"\nPortada incrustada en {incrustadas} canción(es)."
    if sin_portada:
        validacion["resumen"] = (validacion.get("resumen") or "") + f" · {sin_portada} canción(es) sin portada"
    if _cancelado(id_trabajo):
        descartar(id_trabajo)
        return _json(ok=False, cancelado=True, mensaje="Cancelada.")

    analizar = _carpeta_album(archivos, carpeta)
    ficha = dict(id=id_trabajo, servicio=servicio, url=url, analizar=analizar,
                 titulo=os.path.basename(analizar) if analizar != carpeta else f"{len(archivos)} canciones",
                 archivos=len(archivos), validacion=validacion["estado"], resumen=validacion["resumen"],
                 detalle=validacion["detalle"])
    _guardar_ficha(id_trabajo, ficha)
    _fase(id_trabajo, fase="Listo")
    avisos = texto[-600:] if (_ERROR.search(texto) or not ok) else ""
    return _json(ok=True, avisos=avisos, **ficha)


def validar(id_trabajo):
    try:
        with open(_ficha(id_trabajo), encoding="utf-8") as f:
            ficha = json.load(f)
    except (OSError, ValueError):
        return _json(estado="sin_datos", resumen="No hay datos de origen de esta descarga.", detalle="")
    archivos = sorted(_archivos_audio(_carpeta_trabajo(id_trabajo)))
    v = _validar(ficha.get("servicio", ""), ficha.get("url", ""), archivos)
    ficha.update(validacion=v["estado"], resumen=v["resumen"], detalle=v["detalle"])
    _guardar_ficha(id_trabajo, ficha)
    return _json(**v)


def listar_pendientes(activos=""):
    if not os.path.isdir(RUTA_PENDIENTES):
        return "[]"
    no_tocar = set(filter(None, (activos or "").split(",")))
    lista = []
    for nombre in sorted(os.listdir(RUTA_PENDIENTES)):
        ruta = os.path.join(RUTA_PENDIENTES, nombre)
        if not os.path.isdir(ruta) or nombre.startswith(".") or nombre in no_tocar:
            continue
        archivos = [a for a in _archivos_audio(ruta) if _tiene_audio_real(a)]
        if not archivos or not os.path.exists(_ficha(nombre)):
            descartar(nombre)
            continue
        try:
            with open(_ficha(nombre), encoding="utf-8") as f:
                lista.append(json.load(f))
        except (OSError, ValueError):
            descartar(nombre)
    return json.dumps(lista, ensure_ascii=False)


def descartar(id_trabajo):
    shutil.rmtree(_carpeta_trabajo(id_trabajo), ignore_errors=True)
    if os.path.exists(_ficha(id_trabajo)):
        os.remove(_ficha(id_trabajo))
    return "Descarga descartada."


def vaciar(activos=""):
    for i in filter(None, (activos or "").split(",")):
        cancelar(i)
    n = 0
    if os.path.isdir(RUTA_PENDIENTES):
        for nombre in os.listdir(RUTA_PENDIENTES):
            ruta = os.path.join(RUTA_PENDIENTES, nombre)
            if os.path.isdir(ruta):
                shutil.rmtree(ruta, ignore_errors=True)
                n += 1
            elif nombre.endswith((".json", ".json.tmp")):
                os.remove(ruta)
    return str(n)


# ---------------------------------------------------------------- Importar
_ES_VARIOS = re.compile(r"^(?:various(?: artists)?|varios(?: artistas)?|va)$", re.I)

NOMBRES_PORTADA = ("cover.jpg", "folder.jpg", "front.jpg", "cover.jpeg", "cover.png", "folder.png", "front.png")
MAX_PORTADA = 16_000_000


def _tiene_portada(ruta):
    try:
        from mutagen import File as MFile
        f = MFile(ruta)
        if f is None:
            return True
        if hasattr(f, "pictures"):
            return bool(f.pictures)
        tags = f.tags or {}
        if "covr" in tags:
            return True
        return any(str(k).startswith("APIC") for k in tags.keys())
    except Exception:
        return True


def _imagen_de_carpeta(carpeta):
    for base in (carpeta, os.path.dirname(carpeta)):
        if not os.path.isdir(base):
            continue
        nombres = {n.lower(): n for n in os.listdir(base)}
        for n in NOMBRES_PORTADA:
            if n in nombres and os.path.getsize(os.path.join(base, nombres[n])) > 0:
                return os.path.join(base, nombres[n])
        if not _DISCO.match(os.path.basename(carpeta)):
            break
    return None


def _bajar_imagen(url):
    try:
        import requests
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        return r.content
    except ImportError:
        import urllib.request
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.read()


def _mime(datos):
    return "image/png" if datos[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


def _incrustar(ruta, datos):
    ext = os.path.splitext(ruta)[1].lower()
    mime = _mime(datos)
    if ext == ".flac":
        from mutagen.flac import FLAC, Picture
        a = FLAC(ruta)
        p = Picture()
        p.type, p.mime, p.data = 3, mime, datos
        a.clear_pictures()
        a.add_picture(p)
        a.save()
    elif ext in (".m4a", ".mp4"):
        from mutagen.mp4 import MP4, MP4Cover
        a = MP4(ruta)
        a["covr"] = [MP4Cover(datos, MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG)]
        a.save()
    elif ext == ".mp3":
        from mutagen.id3 import ID3, APIC, ID3NoHeaderError
        try:
            a = ID3(ruta)
        except ID3NoHeaderError:
            a = ID3()
        a.delall("APIC")
        a.add(APIC(encoding=3, mime=mime, type=3, desc="", data=datos))
        a.save(ruta, v2_version=3)
    else:
        return False
    return True


def _asegurar_portadas(carpeta, url_portada=""):
    por_carpeta = collections.OrderedDict()
    for a in sorted(_archivos_audio(carpeta)):
        por_carpeta.setdefault(os.path.dirname(a), []).append(a)
    incrustadas = faltan = 0
    bajada = None
    for d, archivos in por_carpeta.items():
        sin = [a for a in archivos if not _tiene_portada(a)]
        if not sin:
            continue
        img = _imagen_de_carpeta(d)
        datos = None
        if img is not None:
            with open(img, "rb") as f:
                datos = f.read()
        elif url_portada:
            if bajada is None:
                bajada = b""
                urls = ([url_portada.replace("_600.", "_org."), url_portada]
                        if "_600." in url_portada else [url_portada])
                for u in urls:
                    try:
                        b = _bajar_imagen(u)
                    except Exception:
                        continue
                    if b and len(b) <= MAX_PORTADA:
                        bajada = b
                        break
            datos = bajada or None
            if datos:
                album_dir = os.path.dirname(d) if _DISCO.match(os.path.basename(d)) else d
                try:
                    with open(os.path.join(album_dir, "cover.jpg" if _mime(datos) == "image/jpeg" else "cover.png"), "wb") as f:
                        f.write(datos)
                except OSError:
                    pass
        if not datos or len(datos) > MAX_PORTADA:
            faltan += len(sin)
            continue
        for a in sin:
            try:
                if _incrustar(a, datos):
                    incrustadas += 1
                else:
                    faltan += 1
            except Exception:
                faltan += 1
    return incrustadas, faltan


def _etiquetas(ruta):
    try:
        from mutagen import File as MFile
        f = MFile(ruta, easy=True)
        tags = (f.tags if f is not None else None) or {}
        return {str(k).lower(): (v[0] if isinstance(v, list) and v else str(v)) for k, v in tags.items()}
    except Exception:
        return {}


def _mayoria(grupo, clave):
    c = collections.Counter(t.get(clave, "").strip() for _, t in grupo)
    c.pop("", None)
    return c.most_common(1)[0][0] if c else None


def _nombre_seguro(texto):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", texto).strip().rstrip(". ")
    b = s.encode("utf-8")[:180]
    return b.decode("utf-8", "ignore") or "_"


def _flexible(texto):
    t = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in t if c.isalnum() and not unicodedata.combining(c)).lower()


def _hijo_flexible(carpeta, nombre):
    exacto = os.path.join(carpeta, nombre)
    if os.path.isdir(exacto):
        return exacto
    clave = _flexible(nombre)
    if clave and os.path.isdir(carpeta):
        for n in os.listdir(carpeta):
            if os.path.isdir(os.path.join(carpeta, n)) and _flexible(n) == clave:
                return os.path.join(carpeta, n)
    return None


def _tiene_otra_musica(carpeta, nombres):
    if not os.path.isdir(carpeta):
        return False
    return any(os.path.splitext(n)[1].lower() in EXT_AUDIO and n.lower() not in nombres
               for n in os.listdir(carpeta) if os.path.isfile(os.path.join(carpeta, n)))


def _quitar_disco(album):
    return re.sub(r"\s*[\(\[]\s*(?:cd|disc|disco|disk)\s*\d+\s*[\)\]]\s*$", "", album, flags=re.I).strip()


class _MejorQueBiblioteca(Exception):
    pass


def _importar(carpeta, anio_original):
    archivos = sorted(_archivos_audio(carpeta))
    grupos = collections.OrderedDict()
    for a in archivos:
        t = _etiquetas(a)
        d = os.path.dirname(a)
        album_dir = os.path.dirname(d) if _DISCO.match(os.path.basename(d)) else d
        grupos.setdefault((album_dir, _quitar_disco(t.get("album", "")).lower()), []).append((a, t))

    os.makedirs(RUTA_BIBLIOTECA, exist_ok=True)
    movidos, informe, carpetas = [], [], []
    for (album_dir, _), g in grupos.items():
        aa = _mayoria(g, "albumartist") or _mayoria(g, "artist")
        if not aa:
            artista = "Artista desconocido"
        elif _ES_VARIOS.match(aa.strip()):
            artista = "Varios artistas"
        else:
            artista = re.sub(r"(?i)\s+(?:feat\.?|ft\.?|featuring)\s+.*$", "", aa).strip()
        album = _quitar_disco(_mayoria(g, "album") or os.path.basename(album_dir)) or "Álbum desconocido"
        anio = None
        claves = ("originaldate", "originalyear", "date") if anio_original else ("date", "originaldate", "originalyear")
        for k in claves:
            m = re.search(r"(1[89]\d\d|20\d\d)", _mayoria(g, k) or "")
            if m:
                anio = m.group(1)
                break

        dir_artista = _nombre_seguro(artista)
        dir_album = _nombre_seguro(f"{anio} - {album}" if anio else album)
        nota = ""
        ruta_artista = _hijo_flexible(RUTA_BIBLIOTECA, dir_artista)
        if ruta_artista is None:
            ruta_artista = os.path.join(RUTA_BIBLIOTECA, dir_artista)
        elif os.path.basename(ruta_artista) != dir_artista:
            nota = f" (el artista ya existía como «{os.path.basename(ruta_artista)}»)"
        nombres = {os.path.basename(a).lower() for a, _ in g}
        ruta_album = _hijo_flexible(ruta_artista, dir_album)
        if ruta_album and _tiene_otra_musica(ruta_album, nombres):
            k = 2
            while _tiene_otra_musica(os.path.join(ruta_artista, f"{dir_album} ({k})"), nombres):
                k += 1
            nota += f" (ya había otro «{dir_album}»: se usa «{dir_album} ({k})»)"
            ruta_album = os.path.join(ruta_artista, f"{dir_album} ({k})")
        ruta_album = ruta_album or os.path.join(ruta_artista, dir_album)

        varias = len({os.path.dirname(a) for a, _ in g}) > 1

        def _destino(a):
            sub = os.path.basename(os.path.dirname(a))
            return os.path.join(ruta_album, sub) if varias and _DISCO.match(sub) else ruta_album

        peores = []
        for a, _ in g:
            actual = os.path.join(_destino(a), os.path.basename(a))
            if os.path.exists(actual):
                (b0, h0), (b1, h1) = _medir(actual), _medir(a)
                if b0 and b1 and b1 >= b0 and h1 >= h0 and (b1, h1) != (b0, h0):
                    peores.append(f"{_formato(b0, h0)} y esta es {_formato(b1, h1)}")
        if peores:
            raise _MejorQueBiblioteca(
                f"No se importó: en la Biblioteca ya hay {len(peores)} canción(es) con menos calidad "
                f"({peores[0]}). Borra las antiguas de «{os.path.relpath(ruta_album, RUTA_BIBLIOTECA)}» y vuelve a Importar."
            )

        n = existian = 0
        for a, _ in g:
            destino_dir = _destino(a)
            os.makedirs(destino_dir, exist_ok=True)
            lrc = os.path.splitext(a)[0] + ".lrc"
            for origen in [a] + ([lrc] if os.path.exists(lrc) else []):
                destino = os.path.join(destino_dir, os.path.basename(origen))
                if os.path.exists(destino):
                    existian += origen == a
                    continue
                shutil.move(origen, destino)
                if origen == a:
                    movidos.append(destino)
                    n += 1
        img = _imagen_de_carpeta(os.path.dirname(g[0][0]))
        if img is not None and n:
            destino = os.path.join(ruta_album, os.path.basename(img).lower())
            if not os.path.exists(destino) and _imagen_de_carpeta(ruta_album) is None:
                try:
                    shutil.move(img, destino)
                except OSError:
                    pass
        carpetas.append(ruta_album)
        rel = os.path.relpath(ruta_album, RUTA_BIBLIOTECA)
        informe.append(f"✓ {rel}: {n} canción(es)"
                       + (f", {existian} ya estaban y se conservaron" if existian else "") + nota)
    return movidos, informe, carpetas


def importar(id_trabajo, anio_original=True):
    carpeta = _carpeta_trabajo(id_trabajo)
    if not os.path.isdir(carpeta):
        return _json(ok=False, informe="La descarga ya no está en DescargasHiFi.", movidos=[], carpetas=[])
    try:
        movidos, informe, carpetas = _importar(carpeta, bool(anio_original))
    except _MejorQueBiblioteca as e:
        return _json(ok=False, informe=str(e), movidos=[], carpetas=[])
    except Exception as e:
        return _json(ok=False, informe=f"No se pudo terminar de importar: {e}", movidos=[], carpetas=[])
    descartar(id_trabajo)
    return _json(ok=True, informe="\n".join(informe), movidos=movidos, carpetas=carpetas)