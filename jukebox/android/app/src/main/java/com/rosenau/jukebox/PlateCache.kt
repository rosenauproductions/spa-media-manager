package com.rosenau.jukebox

import android.content.Context
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import java.io.File
import java.io.FileInputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL

/**
 * Keeps the brain's recorded carousel videos (/plate/idle-<n>.mp4, /plate/turn-<n>.mp4) on the TV.
 * Each recording has its own number, so a saved file never goes out of date: the first time the page asks
 * for one it is downloaded into the app's storage, and from then on it plays from there (no network).
 * When a newer recording arrives, older ones are deleted.
 */
class PlateCache(context: Context) {
    private val dir = File(context.filesDir, "plate").apply { mkdirs() }
    private val name = Regex("""^/plate/((idle|turn)-(\d+)\.(mp4|webm))$""")
    private val lock = Any()

    fun serve(request: WebResourceRequest): WebResourceResponse? {
        if (request.method != "GET") return null
        val m = name.find(request.url.path ?: return null) ?: return null
        val file = File(dir, m.groupValues[1])
        val mime = if (m.groupValues[4] == "mp4") "video/mp4" else "video/webm"
        try {
            synchronized(lock) {
                if (!file.exists()) {
                    download(request.url.toString(), file)
                    tidy(m.groupValues[3])
                }
            }
        } catch (e: Exception) {
            return null   // couldn't keep it: let the web view fetch it straight from the brain
        }
        return respond(file, mime, request.requestHeaders["Range"] ?: request.requestHeaders["range"])
    }

    private fun download(url: String, to: File) {
        val tmp = File(dir, to.name + ".part")
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = 10000; c.readTimeout = 30000
        try {
            if (c.responseCode != 200) throw IllegalStateException("HTTP ${c.responseCode}")
            c.inputStream.use { i -> tmp.outputStream().use { o -> i.copyTo(o, 64 * 1024) } }
            if (!tmp.renameTo(to)) throw IllegalStateException("rename")
        } finally {
            c.disconnect(); tmp.delete()
        }
    }

    private fun tidy(keep: String) {   // only the newest recording's pair stays
        dir.listFiles()?.forEach { f ->
            val n = Regex("""-(\d+)\.""").find(f.name)?.groupValues?.get(1)
            if (n != null && n != keep && (n.toLongOrNull() ?: 0) < (keep.toLongOrNull() ?: 0)) f.delete()
        }
    }

    // video players ask for pieces of the file ("Range: bytes=a-b"); answer those so seeking and looping work
    private fun respond(file: File, mime: String, range: String?): WebResourceResponse {
        val len = file.length()
        val r = range?.let { Regex("""bytes=(\d*)-(\d*)""").find(it) }
        val headers = mutableMapOf("Accept-Ranges" to "bytes", "Cache-Control" to "no-store", "Access-Control-Allow-Origin" to "*")
        if (r == null || len == 0L) {
            headers["Content-Length"] = len.toString()
            return WebResourceResponse(mime, null, 200, "OK", headers, FileInputStream(file))
        }
        var start = r.groupValues[1].toLongOrNull()
        var end = r.groupValues[2].toLongOrNull()
        if (start == null) { start = (len - (end ?: len)).coerceAtLeast(0); end = len - 1 }
        if (end == null || end >= len) end = len - 1
        if (start >= len) start = len - 1
        val count = end - start + 1
        headers["Content-Range"] = "bytes $start-$end/$len"
        headers["Content-Length"] = count.toString()
        val input = FileInputStream(file).apply { skipFully(this, start) }
        return WebResourceResponse(mime, null, 206, "Partial Content", headers, Limited(input, count))
    }

    private fun skipFully(i: InputStream, n: Long) {
        var left = n
        while (left > 0) { val s = i.skip(left); if (s <= 0) break; left -= s }
    }

    private class Limited(private val inner: InputStream, private var left: Long) : InputStream() {
        override fun read(): Int = if (left <= 0) -1 else inner.read().also { if (it >= 0) left-- }
        override fun read(b: ByteArray, off: Int, len: Int): Int {
            if (left <= 0) return -1
            val n = inner.read(b, off, minOf(len.toLong(), left).toInt())
            if (n > 0) left -= n
            return n
        }
        override fun close() = inner.close()
    }
}
