package ua.emergencysky.alerts.gnss

import org.junit.Assert.assertEquals
import org.junit.Test
import ua.emergencysky.alerts.osnma.Gst

private const val WEEK = 604_800L
private const val NANOS = 1_000_000_000L

private fun gps(week: Long, towSeconds: Double): Long = week * WEEK * NANOS + (towSeconds * NANOS).toLong()

class GalileoTimeTest {
    @Test
    fun gstWeekIsGpsWeekMinus1024AndThePageStartsAtTheEvenSecondBeforeTheLastOne() {
        assertEquals(Gst(1376, 98), inavPageStart(gps(2400, 100.3)))
        assertEquals(Gst(1376, 98), inavPageStart(gps(2400, 101.9)))
        assertEquals(Gst(1376, 100), inavPageStart(gps(2400, 102.0)))
    }

    @Test
    fun aPageDeliveredJustAfterTheWeekStartsBelongsToThePreviousWeek() {
        assertEquals(Gst(1375, 604_798), inavPageStart(gps(2400, 1.0)))
    }

    @Test
    fun anchorExtrapolatesByElapsedTime() {
        val anchor = GpsTimeAnchor(elapsedMs = 10_000, gpsNanos = gps(2400, 50.0))
        assertEquals(gps(2400, 52.5), anchor.gpsNanosAt(12_500))
    }

    @Test
    fun gstSecondsCountWholeWeeks() {
        assertEquals(1376 * WEEK + 98, gstSeconds(Gst(1376, 98)))
    }
}
