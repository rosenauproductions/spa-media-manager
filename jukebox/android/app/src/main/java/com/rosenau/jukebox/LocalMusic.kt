package com.rosenau.jukebox

import android.content.ContentUris
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.util.Size
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.FileInputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URLDecoder
import kotlin.concurrent.thread

/**
 * Music stored on the TV itself, or on a USB stick plugged into it (Android indexes both).
 * A tiny web server on 127.0.0.1 hands the page the list of songs, the songs themselves
 * (with byte ranges, so seeking works) and album pictures. Only this app can reach it.
 */
class LocalMusic(private val ctx: Context) {
    @Volatile var port = 0
        private set
    private var server: ServerSocket? = null

    fun start(): Int {
        if (server != null) return port
        val s = ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"))
        server = s
        port = s.localPort
        thread(isDaemon = true, name = "local-music") {
            while (!s.isClosed) {
                val c = try { s.accept() } catch (e: Exception) { break }
                thread(isDaemon = true) { handle(c) }
            }
        }
        return port
    }

    private val audioUri: Uri = MediaStore.Audio.Media.EXTERNAL_CONTENT_URI

    /** Every song Android knows about: device storage and USB drives. */
    fun library(): JSONArray {
        val out = JSONArray()
        val cols = arrayOf(
            MediaStore.Audio.Media._ID, MediaStore.Audio.Media.TITLE, MediaStore.Audio.Media.ARTIST,
            MediaStore.Audio.Media.ALBUM, MediaStore.Audio.Media.ALBUM_ID, MediaStore.Audio.Media.DURATION,
            MediaStore.Audio.Media.TRACK,
        )
        ctx.contentResolver.query(audioUri, cols, MediaStore.Audio.Media.IS_MUSIC + " != 0", null, null)?.use { c ->
            while (c.moveToNext()) {
                val track = c.getInt(6)
                out.put(JSONObject().apply {
                    put("id", "tv" + c.getLong(0))
                    put("title", c.getString(1) ?: "")
                    put("artist", (c.getString(2) ?: "").let { if (it == "<unknown>") "" else it })
                    put("album", c.getString(3) ?: "")
                    put("album_id", "tva" + c.getLong(4))
                    put("duration", c.getLong(5) / 1000)
                    put("track", if (track >= 1000) track % 1000 else track)   // 2003 = disc 2, track 3
                    put("disc", if (track >= 1000) track / 1000 else 1)
                })
            }
        }
        return out
    }

    fun albumArt(albumId: Long): ByteArray? {
        val bmp: Bitmap? = try {
            if (Build.VERSION.SDK_INT >= 29) {
                ctx.contentResolver.loadThumbnail(
                    ContentUris.withAppendedId(MediaStore.Audio.Albums.EXTERNAL_CONTENT_URI, albumId), Size(500, 500), null)
            } else {
                val u = ContentUris.withAppendedId(Uri.parse("content://media/external/audio/albumart"), albumId)
                ctx.contentResolver.openInputStream(u)?.use { BitmapFactory.decodeStream(it) }
            }
        } catch (e: Exception) { null }
        bmp ?: return null
        val o = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.JPEG, 88, o)
        return o.toByteArray()
    }

    private fun handle(sock: Socket) {
        sock.use { s ->
            try {
                val input = s.getInputStream().bufferedReader(Charsets.ISO_8859_1)
                val first = input.readLine() ?: return
                val parts = first.split(" ")
                if (parts.size < 2) return
                var range: String? = null
                while (true) {
                    val h = input.readLine() ?: break
                    if (h.isEmpty()) break
                    if (h.lowercase().startsWith("range:")) range = h.substringAfter(":").trim()
                }
                val path = URLDecoder.decode(parts[1].substringBefore("?"), "UTF-8")
                val out = s.getOutputStream()
                when {
                    parts[0] == "OPTIONS" -> send(out, 204, "text/plain", ByteArray(0))
                    path == "/library.json" ->
                        send(out, 200, "application/json", JSONObject().put("songs", library()).toString().toByteArray())
                    path.startsWith("/art/tva") -> {
                        val data = path.removePrefix("/art/tva").toLongOrNull()?.let { albumArt(it) }
                        if (data == null) send(out, 404, "text/plain", "no picture".toByteArray()) else send(out, 200, "image/jpeg", data)
                    }
                    path.startsWith("/song/tv") -> {
                        val id = path.removePrefix("/song/tv").toLongOrNull()
                        if (id == null) send(out, 404, "text/plain", ByteArray(0)) else song(out, id, range)
                    }
                    else -> send(out, 404, "text/plain", "not found".toByteArray())
                }
            } catch (e: Exception) { /* the player hung up; fine */ }
        }
    }

    private fun song(out: OutputStream, id: Long, range: String?) {
        val uri = ContentUris.withAppendedId(audioUri, id)
        val mime = ctx.contentResolver.getType(uri) ?: "audio/mpeg"
        val fd = ctx.contentResolver.openFileDescriptor(uri, "r") ?: return send(out, 404, "text/plain", ByteArray(0))
        fd.use {
            val size = it.statSize
            FileInputStream(it.fileDescriptor).use { fin ->
                var start = 0L
                var end = size - 1
                val m = range?.let { r -> Regex("bytes=(\\d*)-(\\d*)").find(r) }
                if (m != null) {
                    val (a, b) = m.destructured
                    if (a.isNotEmpty()) start = a.toLong()
                    if (b.isNotEmpty()) end = minOf(b.toLong(), size - 1)
                    if (a.isEmpty() && b.isNotEmpty()) { start = size - b.toLong(); end = size - 1 }
                }
                if (start > end || start >= size) return send(out, 416, "text/plain", ByteArray(0))
                val len = end - start + 1
                val head = StringBuilder()
                    .append(if (m != null) "HTTP/1.1 206 Partial Content\r\n" else "HTTP/1.1 200 OK\r\n")
                    .append("Content-Type: $mime\r\nAccept-Ranges: bytes\r\nContent-Length: $len\r\n")
                    .append("Access-Control-Allow-Origin: *\r\nAccess-Control-Allow-Private-Network: true\r\nConnection: close\r\n")
                if (m != null) head.append("Content-Range: bytes $start-$end/$size\r\n")
                out.write(head.append("\r\n").toString().toByteArray())
                fin.channel.position(start)
                val buf = ByteArray(64 * 1024)
                var left = len
                while (left > 0) {
                    val n = fin.read(buf, 0, minOf(buf.size.toLong(), left).toInt())
                    if (n <= 0) break
                    out.write(buf, 0, n)
                    left -= n
                }
                out.flush()
            }
        }
    }

    private fun send(out: OutputStream, code: Int, type: String, body: ByteArray) {
        val reason = mapOf(200 to "OK", 204 to "No Content", 404 to "Not Found", 416 to "Range Not Satisfiable")[code] ?: "OK"
        out.write(("HTTP/1.1 $code $reason\r\nContent-Type: $type\r\nContent-Length: ${body.size}\r\n" +
                "Access-Control-Allow-Origin: *\r\nAccess-Control-Allow-Headers: *\r\nAccess-Control-Allow-Private-Network: true\r\nConnection: close\r\n\r\n").toByteArray())
        out.write(body)
        out.flush()
    }
}
