package com.genarocds.simplymusic

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.Settings
import android.view.WindowInsets
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.widget.FrameLayout
import android.window.OnBackInvokedDispatcher
import com.chaquo.python.Python
import org.json.JSONArray
import org.json.JSONObject

/**
 * Una sola pantalla: una WebView con las pantallas (assets/index.html). Todo el trabajo lo hace el motor
 * Python (simply_music.app_api), el mismo que usa el comando de Termux.
 */
class MainActivity : Activity() {
    private lateinit var web: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Python.getInstance().getModule("simply_music.app_api").callAttr("init", filesDir.absolutePath)
        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.webChromeClient = WebChromeClient()   // sin esto, alert() no se muestra
        web.settings.allowFileAccess = true          // portadas (cover.jpg) de la biblioteca nueva
        web.addJavascriptInterface(Bridge(this), "Android")
        web.loadUrl("file:///android_asset/index.html")
        // Android 15+ dibuja la app bajo la barra de estado y la de gestos: se deja su espacio
        val root = FrameLayout(this)
        root.setBackgroundColor(0xFF14191B.toInt())
        root.addView(web)
        if (Build.VERSION.SDK_INT >= 30) {
            root.setOnApplyWindowInsetsListener { v, insets ->
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                insets
            }
        }
        setContentView(root)
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) {
                back()
            }
        }
    }

    @Deprecated("Android 12 y anteriores")
    override fun onBackPressed() = back()

    /** Atrás: la pantalla decide (volver a la anterior); si no tiene adónde volver, se cierra la app. */
    private fun back() {
        web.evaluateJavascript("window.onBack ? onBack() : false") { handled ->
            if (handled != "true") finish()
        }
    }

    override fun onResume() {
        super.onResume()
        // Al volver de Ajustes (permiso de archivos), la pantalla se actualiza
        if (::web.isInitialized) web.evaluateJavascript("window.onResume && onResume()", null)
    }

    fun hasFilesAccess(): Boolean =
        if (Build.VERSION.SDK_INT >= 30) Environment.isExternalStorageManager()
        else checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED

    fun requestFilesAccess() {
        if (Build.VERSION.SDK_INT >= 30) {
            val intent = Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:$packageName"))
            try {
                startActivity(intent)
            } catch (e: Exception) {   // algunos teléfonos no tienen la pantalla directa
                startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
            }
        } else {
            requestPermissions(
                arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE), 1
            )
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        web.evaluateJavascript("window.onResume && onResume()", null)
    }
}

/** Lo único que las pantallas pueden pedirle a Android y al motor. */
class Bridge(private val activity: MainActivity) {
    private val api by lazy { Python.getInstance().getModule("simply_music.app_api") }

    // Solo estas funciones del motor; nada más se puede llamar desde la WebView.
    private val allowed = setOf(
        "get_settings", "save_settings", "simulate", "status", "choose", "apply", "runs", "undo", "list_dirs",
        "quarantine_bad", "list_bad", "restore_bad", "delete_bad", "library"
    )

    @JavascriptInterface
    fun call(name: String, argsJson: String): String {
        if (name !in allowed) return JSONObject().put("error", "función no permitida: $name").toString()
        return try {
            val args = JSONArray(argsJson)
            val values = Array<Any?>(args.length()) { i -> if (args.isNull(i)) null else args.get(i) }
            api.callAttr(name, *values).toString()
        } catch (e: Exception) {
            JSONObject().put("error", e.message ?: e.toString()).toString()
        }
    }

    @JavascriptInterface
    fun hasFilesAccess(): Boolean = activity.hasFilesAccess()

    @JavascriptInterface
    fun requestFilesAccess() = activity.runOnUiThread { activity.requestFilesAccess() }

    /** Después de copiar: avisa a Android para que el reproductor vea la música nueva sin reiniciar. */
    @JavascriptInterface
    fun scanMedia(pathsJson: String) {
        val list = JSONArray(pathsJson)
        val paths = Array(list.length()) { list.getString(it) }
        if (paths.isNotEmpty()) MediaScannerConnection.scanFile(activity, paths, null, null)
    }

    /** Pantalla encendida mientras copia: Android pausa las apps con la pantalla apagada. */
    @JavascriptInterface
    fun keepAwake(on: Boolean) = activity.runOnUiThread {
        if (on) activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        else activity.window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }
}
