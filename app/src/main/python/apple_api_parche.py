"""Parche de gamdl 2.4.2 para la sesión web de Apple Music.

gamdl 2.4.2 busca en music.apple.com el archivo «assets/index-legacy-*.js» y, dentro de él, un token que empieza
por «eyJh». Apple ya no sirve esos nombres: ahora el archivo es «assets/index~*.js» y el token es un JWT
cuyo payload dice «AMPWebPlay». Aquí se sobrescribe solo esa parte; el resto es idéntico a gamdl 2.4.2.
"""

import base64
import re
from http.cookiejar import MozillaCookieJar

import requests
from gamdl.apple_music_api import AppleMusicApi


def _token_web(texto):
    """Devuelve el primer JWT de la web de Apple Music (payload con «AMPWebPlay»), o None."""
    for candidato in re.findall(r"eyJ0eXAi[A-Za-z0-9_.\-]+", texto):
        partes = candidato.split(".")
        if len(partes) != 3:
            continue
        payload = partes[1]
        datos = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8", "ignore")
        if "AMPWebPlay" in datos:
            return candidato
    return None


class AppleMusicApiParche(AppleMusicApi):
    def _set_session(self):
        self.session = requests.Session()
        if self.cookies_path:
            cookies = MozillaCookieJar(self.cookies_path)
            cookies.load(ignore_discard=True, ignore_expires=True)
            self.session.cookies.update(cookies)
            media_user_token = self.session.cookies.get_dict().get("media-user-token")
            if not media_user_token:
                raise ValueError(
                    "media-user-token not found in cookies. "
                    "Make sure you're logged in to Apple Music, have an active subscription, and "
                    "exported the cookies from the Apple Music homepage."
                )
        else:
            media_user_token = ""
        self.session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:95.0) Gecko/20100101 Firefox/95.0",
                "Accept": "application/json",
                "Accept-Language": "en-US,en;q=0.5",
                "Accept-Encoding": "gzip, deflate, br",
                "content-type": "application/json",
                "Media-User-Token": media_user_token,
                "x-apple-renewal": "true",
                "DNT": "1",
                "Connection": "keep-alive",
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-site",
                "origin": self.APPLE_MUSIC_HOMEPAGE_URL,
            }
        )
        home_page = self.session.get(self.APPLE_MUSIC_HOMEPAGE_URL).text
        # Antes: r"/(assets/index-legacy-[^/]+\.js)"
        coincidencia = re.search(r"/(assets/index[^\"'/]*\.js)", home_page)
        if not coincidencia:
            raise ValueError("No encontré el script principal de Apple Music en la página de inicio.")
        index_js_uri = coincidencia.group(1)
        index_js_page = self.session.get(
            f"{self.APPLE_MUSIC_HOMEPAGE_URL}/{index_js_uri}"
        ).text
        # Antes: re.search('(?=eyJh)(.*?)(?=")', ...), que ya no encuentra el token
        token = _token_web(index_js_page)
        if not token:
            raise ValueError("No encontré el token de la web de Apple Music en su script.")
        self.session.headers.update({"authorization": f"Bearer {token}"})
        self.session.params = {"l": self.language}
        self._set_storefront()


def aplicar_parche():
    """La CLI de gamdl crea su propia AppleMusicApi, así que el parche se instala en la clase original:
    a partir de aquí, todas las instancias usan la sesión corregida."""
    AppleMusicApi._set_session = AppleMusicApiParche._set_session
