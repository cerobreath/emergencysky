package ua.emergencysky.alerts.location

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import ua.emergencysky.alerts.geo.LatLon
import ua.emergencysky.alerts.integrity.GnssFix
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.integrity.IntegrityState

class AlertLocationTest {
    private val live = GnssFix(10_000, LatLon(51.49, 31.29), 5.0, 0, null, 1_000, false)
    private val manual = PinnedPoint(LatLon(51.50, 31.30), 2_000)
    private val lastTrusted = PinnedPoint(LatLon(51.40, 31.20), 3_000)

    private fun report(state: IntegrityState, trusted: GnssFix? = null) =
        IntegrityReport.INITIAL.copy(state = state, lastFix = trusted, trustedFix = trusted)

    @Test
    fun trustedGnssWinsOverEverything() {
        val location = resolveAlertLocation(report(IntegrityState.OK, live), manual, lastTrusted)
        assertEquals(LocationSource.GNSS, location.source)
        assertEquals(live.position, location.position)
        assertEquals(LocationNotice.NONE, location.notice)
    }

    @Test
    fun jammingWithoutAPickedPlaceSendsNoAlarmAndAsksForOne() {
        for (state in listOf(IntegrityState.JAMMED, IntegrityState.SPOOFED)) {
            val location = resolveAlertLocation(report(state, live), null, lastTrusted)
            assertFalse(location.alarmsAllowed)
            assertEquals(LocationNotice.INTERFERENCE_PICK, location.notice)
        }
    }

    @Test
    fun jammingWithAPickedPlaceAlarmsForThatPlace() {
        val location = resolveAlertLocation(report(IntegrityState.JAMMED, live), manual, lastTrusted)
        assertTrue(location.alarmsAllowed)
        assertEquals(LocationSource.MANUAL, location.source)
        assertEquals(LocationNotice.INTERFERENCE_USING_MANUAL, location.notice)
    }

    @Test
    fun withoutAFixTheNewestKnownPlaceIsUsedQuietly() {
        val location = resolveAlertLocation(report(IntegrityState.NO_FIX), manual, lastTrusted)
        assertEquals(LocationSource.LAST_TRUSTED_FIX, location.source)
        assertEquals(LocationNotice.NONE, location.notice)
        val repicked = resolveAlertLocation(report(IntegrityState.NO_FIX), manual.copy(wallMs = 4_000), lastTrusted)
        assertEquals(LocationSource.MANUAL, repicked.source)
    }

    @Test
    fun nothingKnownAsksForAPlace() {
        val location = resolveAlertLocation(report(IntegrityState.UNKNOWN), null, null)
        assertFalse(location.alarmsAllowed)
        assertEquals(LocationNotice.NO_LOCATION, location.notice)
    }
}
