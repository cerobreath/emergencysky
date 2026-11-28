package ua.emergencysky.alerts.zones

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import ua.emergencysky.alerts.geo.LatLon

const val THREATMAP_SAMPLE = """{"schema":"emergencysky.zones.v1","generated_utc":"2026-11-28T12:34:56Z","eta_scale":{"sensitive":1.0,"standard":1.0},"zones":[{"warning_id":"warning:7","track_id":7,"updated_utc":"2026-11-28T12:34:56Z","threat":"Шахед","position":{"latitude_deg":51.7,"longitude_deg":31.3},"speed_kmh":180.0,"heading_deg":180.0,"ellipse":{"latitude_deg":51.497652638668285,"longitude_deg":31.30000000000001,"semi_major_km":53.276495649534674,"semi_minor_km":48.12255235579423,"bearing_deg":270.0},"horizon_min":15}]}"""

class ZoneContractTest {
    private val zone = parseZoneDocument(THREATMAP_SAMPLE).zones.single()

    @Test
    fun parsesTheDocumentThreatmapPublishes() {
        val document = parseZoneDocument(THREATMAP_SAMPLE)
        assertEquals(mapOf("sensitive" to 1.0, "standard" to 1.0), document.etaScale)
        assertEquals("warning:7", zone.warningId)
        assertEquals("Шахед", zone.threat)
        assertEquals(180.0, zone.speedKmh!!, 0.0)
    }

    @Test(expected = UnsupportedZoneSchema::class)
    fun rejectsAnotherSchema() {
        parseZoneDocument(THREATMAP_SAMPLE.replace("emergencysky.zones.v1", "emergencysky.zones.v2"))
    }

    @Test
    fun ellipseAndEtaMatchThreatmapRiskModel() {
        val expected = listOf(
            Triple(LatLon(51.4941, 31.29433), true, 5.343 to 9.9226),
            Triple(LatLon(51.497652638668285, 32.05000000000001), true, 13.1781 to 24.4737),
            Triple(LatLon(51.94765263866829, 31.3), false, 6.4255 to 11.933),
            Triple(LatLon(50.45, 30.52), false, 34.8348 to 64.6933),
        )
        for ((point, inside, eta) in expected) {
            assertEquals(point.toString(), inside, ellipseContains(zone.ellipse, point))
            val computed = addressEta(zone, point)!!
            assertEquals(eta.first, computed.lower, 1e-3)
            assertEquals(eta.second, computed.upper, 1e-3)
        }
    }

    @Test
    fun alarmNeedsInsideZoneAndEtaWithinTheTier() {
        val chernihiv = LatLon(51.4941, 31.29433)
        assertTrue(evaluateZone(zone, chernihiv, Sensitivity.STANDARD, mapOf("standard" to 1.0)).alarm)
        assertFalse(evaluateZone(zone, chernihiv, Sensitivity.STANDARD, mapOf("standard" to 2.0)).alarm)
        val east = LatLon(51.497652638668285, 32.05000000000001)
        assertFalse(evaluateZone(zone, east, Sensitivity.STANDARD, emptyMap()).alarm)
        assertTrue(evaluateZone(zone, east, Sensitivity.SENSITIVE, emptyMap()).alarm)
        assertFalse(evaluateZone(zone.copy(speedKmh = null), chernihiv, Sensitivity.SENSITIVE, emptyMap()).alarm)
    }
}
