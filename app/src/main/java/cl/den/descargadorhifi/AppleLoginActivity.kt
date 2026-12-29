package cl.den.descargadorhifi

import android.annotation.SuppressLint
import android.app.Activity
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import com.chaquo.python.Python
import org.json.JSONObject

/** Inicio de sesión de Apple Music dentro de la app: al terminar, pasa las cookies a gamdl. */
class AppleLoginActivity : Activity() {
    private lateinit var web: WebView
    @Volatile private var guardando = false

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val cookies = CookieManager.getInstance()
        cookies.setAcceptCookie(true)
        web = WebView(this)
        cookies.setAcceptThirdPartyCookies(web, true)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        // Apple puede rechazar el user-agent de WebView («; wv»): se usa uno de Chrome
        web.settings.userAgentString = web.settings.userAgentString
            .replace("; wv", "")
            .replace("Version/4.0 ", "")
        web.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                if (guardando) return
                val cabecera = cookies.getCookie("https://music.apple.com") ?: return
                if (!cabecera.contains("media-user-token=")) return
                guardando = true
                Thread {
                    val raw = try {
                        Python.getInstance().getModule("motor")
                            .callAttr("login_apple_cookies", cabecera).toString()
                    } catch (e: Throwable) {
                        JSONObject().put("ok", false).put("mensaje", e.message ?: "error").toString()
                    }
                    this@AppleLoginActivity.runOnUiThread {
                        val ok = try { JSONObject(raw).optBoolean("ok", false) } catch (_: Exception) { false }
                        Toast.makeText(
                            this@AppleLoginActivity,
                            if (ok) "Sesión de Apple Music guardada" else "No se pudo guardar la sesión de Apple Music",
                            Toast.LENGTH_LONG
                        ).show()
                        if (ok) this@AppleLoginActivity.finish() else guardando = false
                    }
                }.start()
            }
        }
        setContentView(web)
        web.loadUrl("https://music.apple.com/")
    }

    override fun onBackPressed() {
        if (this::web.isInitialized && web.canGoBack()) web.goBack() else super.onBackPressed()
    }
}
