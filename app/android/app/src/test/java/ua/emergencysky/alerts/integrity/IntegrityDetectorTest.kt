package ua.emergencysky.alerts.integrity

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import ua.emergencysky.alerts.geo.LatLon

private const val L1_HZ = 1_575.42e6
private const val UTC_ORIGIN = 1_790_000_000_000L
private val CHERNIHIV = LatLon(51.4941, 31.29433)
private val MOSCOW = LatLon(55.7558, 37.6173)
private val KURSK = LatLon(51.7304, 36.1926)

private fun satellites(cn0: Double, count: Int = 10, spread: Boolean = true) = (1..count).map {
    val value = if (spread) cn0 - (it % 4) * 3.0 else cn0
    SatelliteSignal(Constellation.GPS, it, L1_HZ, value, 10.0 + it * 7.0, true)
}

private fun epoch(second: Int, cn0: Double?, agc: Double?, spread: Boolean = true) = GnssEpoch(
    second * 1000L,
    cn0?.let { satellites(it, spread = spread) }.orEmpty().map { SignalReading(it.constellation, it.carrierHz, it.cn0DbHz) },
    agc?.let { listOf(AgcReading(Constellation.GPS, L1_HZ, it)) }.orEmpty(),
)

private fun fix(second: Int, at: LatLon = CHERNIHIV, timeOffsetMs: Long = 0, mock: Boolean = false) = GnssFix(
    second * 1000L, at, 8.0, UTC_ORIGIN + second * 1000L + timeOffsetMs, UTC_ORIGIN + second * 1000L, 1_000, mock,
)

private class Run(val detector: IntegrityDetector = IntegrityDetector()) {
    var second = 0
    lateinit var last: IntegrityReport

    fun step(seconds: Int, cn0: Double?, agc: Double?, at: LatLon? = CHERNIHIV, spread: Boolean = true): Run {
        repeat(seconds) {
            cn0?.let { last = detector.onSatelliteStatus(second * 1000L, satellites(it, spread = spread)) }
            at?.let { last = detector.onFix(fix(second, it)) }
            last = detector.onEpoch(epoch(second, cn0, agc, spread))
            second += 1
        }
        return this
    }

    fun pause(seconds: Int): Run {
        second += seconds
        return this
    }
}

class IntegrityDetectorTest {
    @Test
    fun cleanSkyIsOkAndTrustsTheFix() {
        val run = Run().step(60, 45.0, -2.0)
        assertEquals(IntegrityState.OK, run.last.state)
        assertEquals(CHERNIHIV, run.last.trustedFix?.position)
        assertTrue(run.last.agcAvailable)
    }

    @Test
    fun agcAndCn0DroppingTogetherIsJammingAndHoldsUntilAgcRecovers() {
        val run = Run().step(60, 45.0, -2.0).step(15, 22.0, -11.0, at = null)
        assertEquals(IntegrityState.JAMMED, run.last.state)
        assertTrue(Indicator.AGC_CN0_DROP in run.last.indicators)
        run.step(120, null, -11.0, at = null)
        assertEquals(IntegrityState.JAMMED, run.last.state)
        run.step(15, 45.0, -2.0)
        assertEquals(IntegrityState.JAMMED, run.last.state)
        run.step(25, 45.0, -2.0)
        assertEquals(IntegrityState.OK, run.last.state)
    }

    @Test
    fun goingIndoorsRaisesGainAndIsOnlyALostFix() {
        val run = Run().step(60, 45.0, -2.0).step(30, 18.0, 3.0, at = null)
        assertEquals(IntegrityState.NO_FIX, run.last.state)
        assertTrue(run.last.indicators.none { it.kind != IndicatorKind.SUPPORTING })
    }

    @Test
    fun strongerSignalsWithLowerGainIsSpoofing() {
        val run = Run().step(60, 42.0, -2.0).step(15, 54.0, -9.0)
        assertEquals(IntegrityState.SPOOFED, run.last.state)
        assertTrue(Indicator.CN0_RISE_AGC_DROP in run.last.indicators)
        assertEquals(CHERNIHIV, run.last.trustedFix?.position)
    }

    @Test
    fun gnssTimeAwayFromNetworkTimeIsSpoofingAndClearsWhenItAgrees() {
        val detector = IntegrityDetector()
        var report = detector.report(0)
        for (second in 1..3) {
            detector.onSatelliteStatus(second * 1000L, satellites(45.0))
            report = detector.onFix(fix(second, timeOffsetMs = 5_000))
        }
        assertEquals(IntegrityState.SPOOFED, report.state)
        assertTrue(Indicator.TIME_MISMATCH in report.indicators)
        for (second in 4..6) {
            detector.onSatelliteStatus(second * 1000L, satellites(45.0))
            report = detector.onFix(fix(second))
        }
        assertEquals(IntegrityState.OK, report.state)
    }

    @Test
    fun timeIsComparedOnlyUnderOpenSky() {
        val detector = IntegrityDetector()
        var report = detector.report(0)
        for (second in 1..5) {
            detector.onSatelliteStatus(second * 1000L, satellites(45.0).map { it.copy(elevationDeg = 20.0) })
            report = detector.onFix(fix(second, timeOffsetMs = 5_000))
        }
        assertTrue(Indicator.TIME_MISMATCH !in report.indicators)
    }

    @Test
    fun losingEverySignalWhileTheGainDipsIsOnlyALostFix() {
        val run = Run().step(60, 35.0, -2.0).step(30, null, -7.0, at = null)
        assertEquals(IntegrityState.NO_FIX, run.last.state)
        assertTrue(run.last.indicators.isEmpty())
    }

    @Test
    fun dropsSmallerThanTwentyPercentAreNotJamming() {
        val run = Run().step(60, 45.0, -2.0).step(30, 40.0, -5.0, at = null)
        assertEquals(IntegrityState.NO_FIX, run.last.state)
        assertTrue(run.last.indicators.isEmpty())
    }

    @Test
    fun changeChecksStartAfterFifteenEpochs() {
        val run = Run().step(5, 45.0, -2.0).step(9, 20.0, -12.0, at = null)
        assertTrue(Indicator.AGC_CN0_DROP !in run.last.indicators)
        run.step(1, 20.0, -12.0, at = null)
        assertTrue(Indicator.AGC_CN0_DROP in run.last.indicators)
    }

    @Test
    fun aGapLongerThanTenSecondsRestartsTheWindows() {
        val run = Run().step(60, 45.0, -2.0).pause(11).step(20, 20.0, -12.0, at = null)
        assertEquals(IntegrityState.NO_FIX, run.last.state)
        assertTrue(run.last.indicators.isEmpty())
    }

    @Test
    fun aFixThatTeleportsIsSpoofedUntilThePositionComesBackWithinReach() {
        val run = Run().step(30, 45.0, -2.0)
        run.step(20, 45.0, -2.0, at = MOSCOW)
        assertEquals(IntegrityState.SPOOFED, run.last.state)
        assertTrue(Indicator.POSITION_JUMP in run.last.indicators)
        assertEquals(CHERNIHIV, run.last.trustedFix?.position)
        run.step(1, 45.0, -2.0, at = LatLon(51.50, 31.30))
        assertEquals(IntegrityState.OK, run.last.state)
    }

    @Test
    fun aFixFarFromTheNetworkLocationIsSpoofedEvenWithoutHistory() {
        val detector = IntegrityDetector()
        detector.onNetworkFix(NetworkFix(0, CHERNIHIV, 1_500.0))
        var report = detector.onFix(fix(0, KURSK))
        assertEquals(IntegrityState.OK, report.state)
        assertEquals(null, report.trustedFix)
        for (second in 1..12) report = detector.onFix(fix(second, KURSK))
        assertEquals(IntegrityState.SPOOFED, report.state)
        assertTrue(Indicator.NETWORK_MISMATCH in report.indicators)
    }

    @Test
    fun mockLocationIsNeverTrusted() {
        val report = IntegrityDetector().onFix(fix(0, mock = true))
        assertEquals(IntegrityState.SPOOFED, report.state)
        assertEquals(null, report.trustedFix)
    }

    @Test
    fun jammingAlreadyPresentAtStartIsSeenOnlyAgainstALearnedBaseline() {
        val key = BandKey(Constellation.GPS, Band.L1)
        val withoutBaseline = Run().step(30, null, -12.0, at = null)
        assertEquals(IntegrityState.NO_FIX, withoutBaseline.last.state)
        val learned = AgcBaseline(mapOf(key to AgcBaseline.Stat(-2.0, 1_000)))
        val withBaseline = Run(IntegrityDetector(baseline = learned)).step(30, null, -12.0, at = null)
        assertEquals(IntegrityState.JAMMED, withBaseline.last.state)
        assertTrue(Indicator.AGC_BELOW_BASELINE in withBaseline.last.indicators)
    }

    @Test
    fun baselineLearnsOnlyFromCleanEpochsAndSurvivesEncoding() {
        val run = Run().step(400, 45.0, -2.5).step(60, 20.0, 4.0, at = null)
        val key = BandKey(Constellation.GPS, Band.L1)
        val learned = run.detector.baseline.usable(key, 300)!!
        assertEquals(-2.5, learned, 1e-6)
        val decoded = AgcBaseline.decode(run.detector.baseline.encode())
        assertEquals(run.detector.baseline.snapshot, decoded.snapshot)
    }

    @Test
    fun identicalStrongSignalsAcrossTheSkyAreSpoofingAfterAHold() {
        val run = Run().step(5, 56.0, null, spread = false)
        assertEquals(IntegrityState.OK, run.last.state)
        run.step(10, 56.0, null, spread = false)
        assertEquals(IntegrityState.SPOOFED, run.last.state)
        assertTrue(Indicator.UNIFORM_CN0 in run.last.indicators && Indicator.STRONG_CN0 in run.last.indicators)
    }

    @Test
    fun gainWithoutAnyTrackedSatelliteIsALostFixWithAgc() {
        val run = Run().step(30, null, 6.0, at = null)
        assertEquals(IntegrityState.NO_FIX, run.last.state)
        assertTrue(run.last.agcAvailable)
        assertFalse(run.last.agcMissing)
        assertTrue(run.last.indicators.isEmpty())
    }

    @Test
    fun agcIsMissingOnlyWhenSignalsArriveWithoutIt() {
        assertFalse(IntegrityDetector().report(0).agcMissing)
        assertTrue(Run().step(30, 45.0, null).last.agcMissing)
    }

    @Test
    fun silenceMakesTheStateUnknown() {
        val detector = IntegrityDetector()
        detector.onEpoch(epoch(0, 45.0, -2.0))
        assertEquals(IntegrityState.UNKNOWN, detector.report(120_000).state)
    }

    @Test
    fun carrierFrequenciesMapToBands() {
        assertEquals(Band.L1, bandOf(1_575.42e6))
        assertEquals(Band.L5, bandOf(1_176.45e6))
        assertEquals(Band.G1, bandOf(1_602.5625e6))
        assertEquals(Band.B1I, bandOf(1_561.098e6))
        assertEquals(Band.E5B, bandOf(1_207.14e6))
        assertEquals(Band.L1, bandOf(null))
    }
}
