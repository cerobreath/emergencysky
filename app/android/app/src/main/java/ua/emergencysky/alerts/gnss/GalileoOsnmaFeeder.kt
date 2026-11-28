package ua.emergencysky.alerts.gnss

import ua.emergencysky.alerts.integrity.OsnmaObservation
import ua.emergencysky.alerts.osnma.Gst
import ua.emergencysky.alerts.osnma.InavBand
import ua.emergencysky.alerts.osnma.Osnma
import ua.emergencysky.alerts.osnma.operationalOsnma
import ua.emergencysky.alerts.osnma.splitAndroidGalileoInav

private val GALILEO_SVNS = 1..36
private const val DUMMY_WORD_TYPE = 63
private const val AUTHENTICATION_FRESH_SECONDS = 600L
private const val DONT_USE = "dont-use"
private const val EVEN_PAGE_TYPE_BIT = 1
private const val ODD_PAGE_TYPE_BIT = 115

enum class PageVerdict { FED, BAD_PARITY, UNKNOWN_SATELLITE, MALFORMED, ALERT_PAGE, DUMMY_WORD }

class GalileoOsnmaFeeder(private val osnma: Osnma = operationalOsnma()) {
    var pagesFed = 0
        private set
    var pagesSkipped = 0
        private set
    private var latestGst: Gst? = null

    fun onInavPage(data: ByteArray, svid: Int, parityPassed: Boolean, pageStart: Gst): PageVerdict {
        val verdict = feed(data, svid, parityPassed, pageStart)
        if (verdict == PageVerdict.FED) pagesFed += 1 else pagesSkipped += 1
        return verdict
    }

    fun observation(elapsedMs: Long): OsnmaObservation {
        val stats = osnma.stats
        val now = latestGst
        val trusted = stats.krootVerified && stats.nmaStatus != DONT_USE
        val authenticated = if (now == null || !trusted) emptySet() else GALILEO_SVNS.filter { svn ->
            val data = osnma.cedAndStatus(svn) ?: return@filter false
            gstSeconds(now) - gstSeconds(data.gst) <= AUTHENTICATION_FRESH_SECONDS
        }.toSet()
        return OsnmaObservation(elapsedMs, stats.tagsVerified, stats.tagsFailed, authenticated, stats.nmaStatus)
    }

    private fun feed(data: ByteArray, svid: Int, parityPassed: Boolean, pageStart: Gst): PageVerdict {
        if (!parityPassed) return PageVerdict.BAD_PARITY
        if (svid !in GALILEO_SVNS) return PageVerdict.UNKNOWN_SATELLITE
        val page = splitAndroidGalileoInav(data)?.takeIf { it.evenOddValid } ?: return PageVerdict.MALFORMED
        if (bitAt(data, EVEN_PAGE_TYPE_BIT) || bitAt(data, ODD_PAGE_TYPE_BIT)) return PageVerdict.ALERT_PAGE
        if ((page.word[0].toInt() and 0xFF) ushr 2 == DUMMY_WORD_TYPE) return PageVerdict.DUMMY_WORD
        latestGst = pageStart
        osnma.feedInav(page.word, svid, pageStart, InavBand.E1B)
        osnma.feedOsnma(page.osnma, svid, pageStart)
        return PageVerdict.FED
    }
}

private fun bitAt(data: ByteArray, index: Int): Boolean = (data[index / 8].toInt() shr (7 - index % 8)) and 1 == 1
