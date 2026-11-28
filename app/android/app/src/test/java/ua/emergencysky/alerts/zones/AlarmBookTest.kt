package ua.emergencysky.alerts.zones

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AlarmBookTest {
    private val zone = parseZoneDocument(THREATMAP_SAMPLE).zones.single()

    private fun risk(inside: Boolean = true, alarm: Boolean = true, updated: String = zone.updatedUtc) =
        ZoneRisk(zone.copy(updatedUtc = updated), inside, EtaMinutes(5.0, 9.0), alarm)

    @Test
    fun raisesOnceThenRevisesOnlyOnNewTrackData() {
        val book = AlarmBook()
        assertTrue(book.reconcile(listOf(risk())).single() is AlarmAction.Raise)
        assertEquals(emptyList<AlarmAction>(), book.reconcile(listOf(risk())))
        assertTrue(book.reconcile(listOf(risk(updated = "2026-11-28T12:35:30Z"))).single() is AlarmAction.Revise)
    }

    @Test
    fun clearsWhenTheZoneLeavesThePlaceAndNeverRaisesItAgain() {
        val book = AlarmBook()
        book.reconcile(listOf(risk()))
        assertEquals(AlarmAction.Clear("warning:7", ClearReason.LEFT_ZONE), book.reconcile(listOf(risk(inside = false, alarm = false))).single())
        assertEquals(emptyList<AlarmAction>(), book.reconcile(listOf(risk(updated = "2026-11-28T12:40:00Z"))))
    }

    @Test
    fun clearsWhenTheTrackDisappearsFromTheFeed() {
        val book = AlarmBook()
        book.reconcile(listOf(risk()))
        assertEquals(AlarmAction.Clear("warning:7", ClearReason.TRACK_ENDED), book.reconcile(emptyList()).single())
        assertTrue(book.raisedIds.isEmpty())
    }

    @Test
    fun insideButBeyondTheTierKeepsTheRaisedAlarmUntouched() {
        val book = AlarmBook()
        book.reconcile(listOf(risk()))
        assertEquals(emptyList<AlarmAction>(), book.reconcile(listOf(risk(alarm = false, updated = "2026-11-28T12:36:00Z"))))
        assertEquals(setOf("warning:7"), book.raisedIds)
    }
}
