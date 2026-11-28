package ua.emergencysky.alerts.integrity

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OsnmaEvidenceTest {
    private fun seen(elapsedMs: Long, verified: Int, failed: Int, svns: Set<Int> = emptySet()) =
        OsnmaObservation(elapsedMs, verified, failed, svns, "operational")

    @Test
    fun coverageCountsSubframesWithNewlyVerifiedTags() {
        val evidence = OsnmaEvidence()
        evidence.observe(seen(0, 0, 0))
        evidence.observe(seen(31_000, 4, 0, setOf(5, 12)))
        evidence.observe(seen(299_000, 4, 0))
        val summary = evidence.summary(299_000)!!
        assertEquals(10, summary.coveragePercent)
        assertEquals(4, summary.tagsVerified)
        assertEquals(31_000L, summary.lastVerifiedElapsedMs)
    }

    @Test
    fun failuresCountOnlyAfterThePipelineHasProvenItselfWithAVerifiedTag() {
        val neverVerified = OsnmaEvidence()
        neverVerified.observe(seen(0, 0, 0))
        neverVerified.observe(seen(60_000, 0, 5))
        assertFalse(neverVerified.tagFailuresDominate(60_000))

        val proven = OsnmaEvidence()
        proven.observe(seen(0, 0, 0))
        proven.observe(seen(30_000, 6, 0))
        proven.observe(seen(900_000, 6, 3))
        assertTrue(proven.tagFailuresDominate(900_000))
        assertFalse(proven.tagFailuresDominate(1_600_000))
    }

    @Test
    fun aFewFailuresAmongManyVerifiedTagsAreNotSpoofing() {
        val evidence = OsnmaEvidence()
        evidence.observe(seen(0, 0, 0))
        evidence.observe(seen(30_000, 20, 2))
        assertFalse(evidence.tagFailuresDominate(30_000))
    }

    @Test
    fun theDetectorTurnsDominatingTagFailuresIntoSpoofing() {
        val detector = IntegrityDetector()
        detector.onEpoch(GnssEpoch(0, emptyList(), emptyList()))
        detector.onOsnma(seen(0, 0, 0))
        detector.onOsnma(seen(30_000, 6, 0))
        detector.onEpoch(GnssEpoch(59_000, emptyList(), emptyList()))
        val report = detector.onOsnma(seen(60_000, 6, 7))
        assertEquals(IntegrityState.SPOOFED, report.state)
        assertTrue(Indicator.OSNMA_TAG_FAILURE in report.indicators)
    }
}
