package com.rosenau.jukebox

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.KeyEvent
import android.view.View
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.SslErrorHandler
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient

/**
 * The jukebox screen for Fire TV / Android TV: a full-screen web view of the brain's TV page
 * (http://<brain>:8097/tv). The page plays the music itself, straight from the source, or from
 * this TV's own storage / a USB stick (see LocalMusic).
 * First start (or long-press OK / Menu) shows a setup page to enter the brain's address.
 */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private val prefs by lazy { getSharedPreferences("jukebox", Context.MODE_PRIVATE) }
    private val main = Handler(Looper.getMainLooper())
    private var onSetup = false
    private var retries = 0
    private val local by lazy { LocalMusic(this) }
    private val plates by lazy { PlateCache(this) }

    private fun musicPermission(): String =
        if (Build.VERSION.SDK_INT >= 33) "android.permission.READ_MEDIA_AUDIO" else "android.permission.READ_EXTERNAL_STORAGE"

    private fun canReadMusic(): Boolean =
        Build.VERSION.SDK_INT < 23 || checkSelfPermission(musicPermission()) == PackageManager.PERMISSION_GRANTED

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WebView.setWebContentsDebuggingEnabled(true)

        web = WebView(this)
        web.setBackgroundColor(Color.parseColor("#0B0C10"))
        web.isFocusable = true
        web.isFocusableInTouchMode = true
        with(web.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
            cacheMode = WebSettings.LOAD_DEFAULT
            loadWithOverviewMode = true
            useWideViewPort = true
            userAgentString = "$userAgentString JukeboxTV/1"
        }
        web.addJavascriptInterface(Bridge(), "JukeboxApp")
        web.webChromeClient = WebChromeClient()
        web.webViewClient = object : WebViewClient() {
            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame && !onSetup) brainUnreachable(error.description.toString())
            }

            @Deprecated("Needed for Fire OS 5 (API 22)")
            override fun onReceivedError(view: WebView, errorCode: Int, description: String?, failingUrl: String?) {
                if (Build.VERSION.SDK_INT < 23 && !onSetup) brainUnreachable(description ?: "error $errorCode")
            }

            override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
                handler.cancel()
            }

            // The recorded carousel videos are kept on the TV: fetched from the brain once, played from here after
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
                plates.serve(request)

            override fun onPageFinished(view: WebView, url: String) {
                if (!onSetup) retries = 0
            }
        }
        setContentView(web)
        immersive()

        val brain = prefs.getString("brain", "") ?: ""
        if (brain.isEmpty()) showSetup("") else openBrain(brain)
    }

    private fun immersive() {
        @Suppress("DEPRECATION")
        web.systemUiVisibility = (View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_LAYOUT_STABLE)
    }

    private fun openBrain(base: String) {
        onSetup = false
        web.loadUrl(base.trimEnd('/') + "/tv")
        web.requestFocus()
    }

    private fun showSetup(message: String) {
        onSetup = true
        val brain = prefs.getString("brain", "") ?: ""
        val q = "?brain=" + android.net.Uri.encode(brain) + "&msg=" + android.net.Uri.encode(message)
        web.loadUrl("file:///android_asset/setup.html$q")
        web.requestFocus()
    }

    /** The brain isn't answering: retry a few times (it may still be starting), then show setup. */
    private fun brainUnreachable(why: String) {
        retries++
        val brain = prefs.getString("brain", "") ?: ""
        if (retries <= 6) {
            web.loadUrl("file:///android_asset/waiting.html?brain=" + android.net.Uri.encode(brain) + "&try=" + retries)
            main.postDelayed({ if (!onSetup) openBrain(brain) }, 5000L * retries)
        } else {
            showSetup("Couldn't reach the jukebox at $brain ($why)")
        }
    }

    inner class Bridge {
        @JavascriptInterface
        fun save(address: String) {
            var a = address.trim()
            if (a.isEmpty()) return
            if (!a.startsWith("http://") && !a.startsWith("https://")) a = "http://$a"
            if (!a.substringAfter("://").contains(":")) a = "$a:8097"
            prefs.edit().putString("brain", a.trimEnd('/')).apply()
            main.post { retries = 0; openBrain(a) }
        }

        @JavascriptInterface
        fun brain(): String = prefs.getString("brain", "") ?: ""

        @JavascriptInterface
        fun deviceName(): String = Build.MODEL ?: "TV"

        @JavascriptInterface
        fun setup() { main.post { showSetup("") } }

        /** Music on this TV (or a USB stick in it): the address songs play from, or "" (asks for permission). */
        @JavascriptInterface
        fun localMusic(): String {
            if (!canReadMusic()) {
                if (Build.VERSION.SDK_INT >= 23) main.post { requestPermissions(arrayOf(musicPermission()), 7) }
                return ""
            }
            return "http://127.0.0.1:" + local.start()
        }

        @JavascriptInterface
        fun localLibrary(): String = if (canReadMusic()) local.library().toString() else "[]"

        /** An album picture as base64 JPEG, or "". */
        @JavascriptInterface
        fun localArt(albumId: String): String {
            val id = albumId.removePrefix("tva").toLongOrNull() ?: return ""
            val data = local.albumArt(id) ?: return ""
            return android.util.Base64.encodeToString(data, android.util.Base64.NO_WRAP)
        }
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        // Long-press OK, or the Menu button, opens setup (change the brain's address).
        if (event.action == KeyEvent.ACTION_DOWN && !onSetup) {
            if (event.keyCode == KeyEvent.KEYCODE_MENU ||
                ((event.keyCode == KeyEvent.KEYCODE_DPAD_CENTER || event.keyCode == KeyEvent.KEYCODE_ENTER) && event.repeatCount == 8)) {
                showSetup("")
                return true
            }
        }
        if (event.keyCode == KeyEvent.KEYCODE_BACK) {
            if (event.action == KeyEvent.ACTION_UP) {
                if (onSetup) {
                    val brain = prefs.getString("brain", "") ?: ""
                    if (brain.isNotEmpty()) openBrain(brain) else finish()
                } else {
                    // Let the page close its album panel first; leave the app only if it didn't.
                    web.evaluateJavascript("(window.jukeboxBack && window.jukeboxBack()) ? 'y' : 'n'") { r ->
                        if (r?.contains("y") != true) finish()   // leaving the app stops the music
                    }
                }
            }
            return true
        }
        return super.dispatchKeyEvent(event)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, results)
        if (requestCode == 7) web.evaluateJavascript("window.jukeboxLocalReady && window.jukeboxLocalReady()", null)
    }

    override fun onResume() {
        super.onResume()
        immersive()
        web.onResume()
    }

    // Home (or anything else covering the app) stops the jukebox: the music shouldn't keep playing
    // behind other apps. Opening it again starts fresh, which also picks up any update.
    override fun onStop() {
        super.onStop()
        if (!isChangingConfigurations) {
            web.evaluateJavascript("document.querySelectorAll('audio').forEach(function(a){a.pause()})", null)
            finish()
        }
    }

    override fun onDestroy() {
        web.destroy()
        super.onDestroy()
    }
}
