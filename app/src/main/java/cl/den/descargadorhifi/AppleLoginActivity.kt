package cl.den.descargadorhifi

import android.app.Activity
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import com.chaquo.python.Python
import org.json.JSONObject

/** Login de Apple Account dentro de la app, como gamdl 5.0: correo, clave y código 2FA si Apple lo pide. */
class AppleLoginActivity : Activity() {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var email: EditText
    private lateinit var clave: EditText
    private lateinit var codigo: EditText
    private lateinit var boton: Button
    private lateinit var botonCodigo: Button
    private lateinit var estado: TextView

    private fun motor() = Python.getInstance().getModule("motor")

    private val ciclo = object : Runnable {
        override fun run() {
            Thread {
                val st = try { motor().callAttr("login_apple_estado").toString() }
                         catch (e: Throwable) { "❌ ${e.message}" }
                main.post { procesar(st) }
            }.start()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val caja = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 48, 48, 48)
        }
        email = EditText(this).apply {
            hint = "Correo de Apple Account"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
        }
        clave = EditText(this).apply {
            hint = "Clave"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        codigo = EditText(this).apply {
            hint = "Código de verificación"
            inputType = InputType.TYPE_CLASS_NUMBER
            visibility = View.GONE
        }
        estado = TextView(this).apply { setPadding(0, 24, 0, 24) }
        boton = Button(this).apply {
            text = "Iniciar sesión"
            setOnClickListener { iniciar() }
        }
        botonCodigo = Button(this).apply {
            text = "Enviar código"
            visibility = View.GONE
            setOnClickListener { enviarCodigo() }
        }
        listOf<View>(email, clave, codigo, boton, botonCodigo, estado).forEach {
            caja.addView(it, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        setContentView(caja)
    }

    private fun iniciar() {
        val correo = email.text.toString().trim()
        val pass = clave.text.toString()
        boton.isEnabled = false
        estado.text = "Iniciando sesión…"
        Thread {
            val raw = try { motor().callAttr("login_apple_iniciar", correo, pass).toString() }
                      catch (e: Throwable) { JSONObject().put("ok", false).put("mensaje", e.message ?: "error").toString() }
            main.post {
                val json = try { JSONObject(raw) } catch (_: Exception) { JSONObject() }
                if (json.optBoolean("ok", false)) {
                    main.post(ciclo)
                } else {
                    estado.text = json.optString("mensaje", "No se pudo iniciar sesión")
                    boton.isEnabled = true
                }
            }
        }.start()
    }

    private fun enviarCodigo() {
        val c = codigo.text.toString().trim()
        botonCodigo.isEnabled = false
        Thread {
            try { motor().callAttr("login_apple_codigo", c) } catch (_: Throwable) { }
            main.post { botonCodigo.isEnabled = true }
        }.start()
    }

    private fun procesar(st: String) {
        when {
            st == "PIDE_CODIGO" -> {
                codigo.visibility = View.VISIBLE
                botonCodigo.visibility = View.VISIBLE
                estado.text = "Apple pide un código de verificación."
                main.postDelayed(ciclo, 1000)
            }
            st == "EN_CURSO" -> {
                estado.text = "Iniciando sesión…"
                main.postDelayed(ciclo, 1000)
            }
            st.startsWith("✅") -> {
                Toast.makeText(this, "Sesión de Apple Music guardada", Toast.LENGTH_LONG).show()
                finish()
            }
            else -> {
                estado.text = st
                codigo.visibility = View.GONE
                botonCodigo.visibility = View.GONE
                boton.isEnabled = true
            }
        }
    }

    override fun onDestroy() {
        main.removeCallbacks(ciclo)
        super.onDestroy()
    }
}
