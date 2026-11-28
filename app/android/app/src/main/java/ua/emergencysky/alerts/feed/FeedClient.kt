package ua.emergencysky.alerts.feed

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import ua.emergencysky.alerts.zones.ZoneDocument
import ua.emergencysky.alerts.zones.parseZoneDocument

private const val ZONES_PATH = "/v1/zones"
const val FEED_FRESH_MS = 120_000L

data class FeedState(
    val document: ZoneDocument? = null,
    val lastSuccessWallMs: Long? = null,
    val lastError: String? = null,
) {
    fun isFresh(nowWallMs: Long): Boolean = lastSuccessWallMs?.let { nowWallMs - it <= FEED_FRESH_MS } ?: false
}

fun zonesUrl(base: String): String {
    val trimmed = base.trim().trimEnd('/')
    return if (trimmed.endsWith(ZONES_PATH)) trimmed else trimmed + ZONES_PATH
}

class FeedClient(private val url: String) {
    private var etag: String? = null
    private var cached: ZoneDocument? = null

    fun fetch(): ZoneDocument {
        val connection = URL(url).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 5_000
            connection.readTimeout = 8_000
            connection.setRequestProperty("Accept", "application/json")
            val previous = cached
            if (previous != null) etag?.let { connection.setRequestProperty("If-None-Match", it) }
            return when (val code = connection.responseCode) {
                HttpURLConnection.HTTP_OK -> {
                    val body = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                    parseZoneDocument(body).also {
                        cached = it
                        etag = connection.getHeaderField("ETag")
                    }
                }
                HttpURLConnection.HTTP_NOT_MODIFIED -> previous ?: throw IOException("HTTP 304 without a cached feed")
                else -> throw IOException("HTTP $code")
            }
        } finally {
            connection.disconnect()
        }
    }
}
