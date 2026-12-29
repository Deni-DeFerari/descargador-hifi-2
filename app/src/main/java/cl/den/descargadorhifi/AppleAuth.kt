package cl.den.descargadorhifi

import com.chaquo.python.Python
import org.json.JSONObject

data class AppleAuthStep(
    val fin: Boolean,
    val ok: Boolean,
    val pregunta: String,
    val oculto: Boolean,
    val mensaje: String
)

object AppleAuth {

    private fun motor() = Python.getInstance().getModule("motor")

    fun estado(): String = try {
        motor().callAttr("login_apple_estado").toString()
    } catch (e: Throwable) {
        "❌ Error comprobando sesión Apple: ${e.message}"
    }

    fun paso(respuesta: String = ""): AppleAuthStep = try {
        val raw = motor().callAttr("login_apple_auth", respuesta).toString()
        val o = JSONObject(raw)
        val pregunta = o.optString("pregunta", "")
        val ok = o.optBoolean("ok", false)
        AppleAuthStep(
            fin = ok || pregunta.isEmpty(),
            ok = ok,
            pregunta = pregunta,
            oculto = o.optBoolean("oculto", false),
            mensaje = o.optString("mensaje", "")
        )
    } catch (e: Throwable) {
        AppleAuthStep(
            fin = true,
            ok = false,
            pregunta = "",
            oculto = false,
            mensaje = "❌ Error en login Apple: ${e.message}"
        )
    }

    fun cancelar() {
        try {
            motor().callAttr("cancelar_login_apple")
        } catch (_: Throwable) {
        }
    }
}