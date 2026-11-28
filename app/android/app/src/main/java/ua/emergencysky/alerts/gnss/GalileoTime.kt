package ua.emergencysky.alerts.gnss

import ua.emergencysky.alerts.osnma.Gst

private const val NANOS_PER_SECOND = 1_000_000_000L
private const val NANOS_PER_MILLI = 1_000_000L
private const val SECONDS_PER_WEEK = 604_800L
private const val GPS_WEEKS_BEFORE_GST_EPOCH = 1_024L
private const val INAV_PAGE_SECONDS = 2L
private const val E1B_PAGE_PHASE_SECONDS = 1L

data class GpsTimeAnchor(val elapsedMs: Long, val gpsNanos: Long) {
    fun gpsNanosAt(elapsedMs: Long): Long = gpsNanos + (elapsedMs - this.elapsedMs) * NANOS_PER_MILLI
}

fun gstSeconds(gst: Gst): Long = gst.wn * SECONDS_PER_WEEK + gst.tow

fun inavPageStart(gpsNanosAtDelivery: Long): Gst {
    val gst = Math.floorDiv(gpsNanosAtDelivery, NANOS_PER_SECOND) - GPS_WEEKS_BEFORE_GST_EPOCH * SECONDS_PER_WEEK
    val sincePhase = gst - INAV_PAGE_SECONDS - E1B_PAGE_PHASE_SECONDS
    val start = Math.floorDiv(sincePhase, INAV_PAGE_SECONDS) * INAV_PAGE_SECONDS + E1B_PAGE_PHASE_SECONDS
    return Gst(Math.floorDiv(start, SECONDS_PER_WEEK).toInt(), Math.floorMod(start, SECONDS_PER_WEEK).toInt())
}
