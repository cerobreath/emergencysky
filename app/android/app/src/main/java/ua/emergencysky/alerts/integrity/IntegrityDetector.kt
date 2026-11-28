package ua.emergencysky.alerts.integrity

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sqrt
import ua.emergencysky.alerts.geo.haversineKm

enum class IntegrityState { UNKNOWN, OK, NO_FIX, JAMMED, SPOOFED }

enum class IndicatorKind { JAMMING, SPOOFING, SUPPORTING }

enum class Indicator(val kind: IndicatorKind) {
    AGC_CN0_DROP(IndicatorKind.JAMMING),
    AGC_BELOW_BASELINE(IndicatorKind.JAMMING),
    CN0_RISE_AGC_DROP(IndicatorKind.SPOOFING),
    TIME_MISMATCH(IndicatorKind.SPOOFING),
    POSITION_JUMP(IndicatorKind.SPOOFING),
    NETWORK_MISMATCH(IndicatorKind.SPOOFING),
    MOCK_LOCATION(IndicatorKind.SPOOFING),
    OSNMA_TAG_FAILURE(IndicatorKind.SPOOFING),
    UNIFORM_CN0(IndicatorKind.SUPPORTING),
    STRONG_CN0(IndicatorKind.SUPPORTING),
}

data class BandStatus(
    val key: BandKey,
    val signals: Int,
    val recentCn0DbHz: Double?,
    val priorCn0DbHz: Double?,
    val recentAgcDb: Double?,
    val priorAgcDb: Double?,
    val baselineAgcDb: Double?,
)

data class IntegrityReport(
    val state: IntegrityState,
    val indicators: Set<Indicator>,
    val sinceElapsedMs: Long,
    val lastFix: GnssFix?,
    val trustedFix: GnssFix?,
    val bands: List<BandStatus>,
    val agcAvailable: Boolean,
    val osnma: OsnmaSummary? = null,
) {
    val interference: Boolean get() = state == IntegrityState.JAMMED || state == IntegrityState.SPOOFED
    val agcMissing: Boolean get() = !agcAvailable && state != IntegrityState.UNKNOWN

    companion object {
        val INITIAL = IntegrityReport(IntegrityState.UNKNOWN, emptySet(), 0, null, null, emptyList(), false)
    }
}

private class Series(private val capacity: Int) {
    val cn0 = ArrayDeque<Double>()
    val agc = ArrayDeque<Double>()
    var signals = 0

    fun push(cn0Value: Double, agcValue: Double, count: Int) {
        cn0.addLast(cn0Value)
        agc.addLast(agcValue)
        while (cn0.size > capacity) cn0.removeFirst()
        while (agc.size > capacity) agc.removeFirst()
        signals = count
    }
}

private data class Windows(val recentCn0: Double?, val priorCn0: Double?, val recentAgc: Double?, val priorAgc: Double?)

private class Latch(val indicator: Indicator, val recoverAboveDb: Double) {
    var recoveredSinceMs: Long? = null
}

private val AGC_INDICATORS = listOf(Indicator.AGC_CN0_DROP, Indicator.AGC_BELOW_BASELINE, Indicator.CN0_RISE_AGC_DROP)

class IntegrityDetector(
    private val t: Thresholds = Thresholds(),
    val baseline: AgcBaseline = AgcBaseline(),
) {
    private val series = linkedMapOf<BandKey, Series>()
    private val confirmations = mutableMapOf<Pair<Indicator, BandKey>, Int>()
    private val latches = mutableMapOf<Pair<Indicator, BandKey>, Latch>()
    private var lastEpochMs: Long? = null
    private var lastAgcMs: Long? = null
    private var lastFix: GnssFix? = null
    private var trustedFix: GnssFix? = null
    private var networkFix: NetworkFix? = null
    private var mock = false
    private var timeBadFixes = 0
    private var timeGoodFixes = 0
    private var timeMismatch = false
    private var jumpAnchor: GnssFix? = null
    private var networkDisagreeSinceMs: Long? = null
    private var networkAgreeSinceMs: Long? = null
    private var networkMismatch = false
    private var uniform = false
    private var strong = false
    private var supportingSinceMs: Long? = null
    private var state = IntegrityState.UNKNOWN
    private var stateSinceMs = 0L
    private val osnma = OsnmaEvidence()

    fun onEpoch(epoch: GnssEpoch): IntegrityReport {
        val now = epoch.elapsedMs
        lastEpochMs = now
        val signals = epoch.satellites.filter { it.cn0DbHz.isFinite() && it.cn0DbHz > 0 }
        val cn0ByBand = signals.groupBy { it.bandKey }
        val agcByBand = epoch.agc.filter { it.levelDb.isFinite() }
            .groupBy { it.bandKey }
            .mapValues { (_, readings) -> readings.map { it.levelDb }.average() }
        if (agcByBand.isNotEmpty()) lastAgcMs = now
        for (key in cn0ByBand.keys + agcByBand.keys) series.getOrPut(key) { Series(t.recentEpochs + t.priorEpochs) }
        for ((key, band) in series) {
            val strongest = cn0ByBand[key].orEmpty().map { it.cn0DbHz }.sortedDescending().take(t.strongestSignals)
            band.push(if (strongest.isEmpty()) Double.NaN else strongest.average(), agcByBand[key] ?: Double.NaN,
                cn0ByBand[key]?.size ?: 0)
        }
        for ((key, band) in series) checkBand(key, band, now)
        updateSupporting(signals, now)
        val report = evaluate(now)
        if (report.state == IntegrityState.OK) learnBaseline(agcByBand)
        return report
    }

    fun onFix(fix: GnssFix): IntegrityReport {
        mock = fix.mock
        updateTime(fix)
        updateJump(fix)
        updateNetwork(fix)
        lastFix = fix
        val report = evaluate(fix.elapsedMs)
        val disputed = networkDisagreeSinceMs != null || timeBadFixes > 0
        if (report.state != IntegrityState.OK || disputed) return report
        trustedFix = fix
        return report.copy(trustedFix = fix)
    }

    fun onOsnma(observation: OsnmaObservation): IntegrityReport {
        osnma.observe(observation)
        return evaluate(observation.elapsedMs)
    }

    fun onNetworkFix(fix: NetworkFix) {
        networkFix = fix
    }

    fun report(nowElapsedMs: Long): IntegrityReport = evaluate(nowElapsedMs)

    private fun windows(band: Series): Windows {
        val recentCn0Values = band.cn0.takeLast(t.recentEpochs)
        val recentCn0 = meanOf(recentCn0Values, t.minRecentSamples)
            ?: if (recentCn0Values.size >= t.recentEpochs) 0.0 else null
        return Windows(
            recentCn0 = recentCn0,
            priorCn0 = meanOf(band.cn0.dropLast(t.recentEpochs).takeLast(t.priorEpochs), t.minPriorSamples),
            recentAgc = meanOf(band.agc.takeLast(t.recentEpochs), t.minRecentSamples),
            priorAgc = meanOf(band.agc.dropLast(t.recentEpochs).takeLast(t.priorEpochs), t.minPriorSamples),
        )
    }

    private fun checkBand(key: BandKey, band: Series, now: Long) {
        val w = windows(band)
        if (w.recentAgc != null) recoverLatches(key, w.recentAgc, now)
        val changes = w.recentAgc != null && w.priorAgc != null && w.recentCn0 != null && w.priorCn0 != null
        val agcDrop = changes && w.recentAgc - w.priorAgc <= -t.agcDropDb
        val cn0Change = if (changes) w.recentCn0 - w.priorCn0 else 0.0
        val changeRecovery = (w.priorAgc ?: 0.0) - t.agcRecoveryDb
        confirm(Indicator.AGC_CN0_DROP, key, agcDrop && cn0Change <= -t.cn0DropDb, changeRecovery)
        confirm(Indicator.CN0_RISE_AGC_DROP, key, agcDrop && cn0Change >= t.cn0RiseDb, changeRecovery)
        val reference = baseline.usable(key, t.baselineMinSamples)
        val belowBaseline = reference != null && w.recentAgc != null &&
            w.recentAgc <= reference - t.baselineDropDb &&
            (w.recentCn0 == null || w.recentCn0 < t.baselineWeakCn0DbHz)
        confirm(Indicator.AGC_BELOW_BASELINE, key, belowBaseline, (reference ?: 0.0) - t.baselineDropDb / 2)
    }

    private fun recoverLatches(key: BandKey, recentAgc: Double, now: Long) {
        for (indicator in AGC_INDICATORS) {
            val id = indicator to key
            val latch = latches[id] ?: continue
            if (recentAgc < latch.recoverAboveDb) {
                latch.recoveredSinceMs = null
                continue
            }
            val since = latch.recoveredSinceMs ?: now.also { latch.recoveredSinceMs = it }
            if (now - since >= t.recoveryHoldMs) latches.remove(id)
        }
    }

    private fun confirm(indicator: Indicator, key: BandKey, condition: Boolean, recoverAboveDb: Double) {
        val id = indicator to key
        if (!condition) {
            confirmations.remove(id)
            return
        }
        val count = (confirmations[id] ?: 0) + 1
        confirmations[id] = count
        if (count >= t.confirmEpochs && id !in latches) latches[id] = Latch(indicator, recoverAboveDb)
    }

    private fun updateSupporting(signals: List<SatelliteSignal>, now: Long) {
        val used = signals.filter { it.usedInFix }.ifEmpty { signals }
        uniform = used.size >= t.uniformMinSatellites &&
            used.maxOf { it.elevationDeg } - used.minOf { it.elevationDeg } >= t.uniformMinElevationSpreadDeg &&
            standardDeviation(used.map { it.cn0DbHz }) < t.uniformMaxStdDb
        strong = signals.count { it.cn0DbHz >= t.strongCn0DbHz } >= t.strongMinSatellites
        supportingSinceMs = if (uniform && strong) supportingSinceMs ?: now else null
    }

    private fun learnBaseline(agcByBand: Map<BandKey, Double>) {
        for ((key, level) in agcByBand) {
            val strongest = series[key]?.cn0?.lastOrNull() ?: continue
            if (strongest >= t.baselineCleanCn0DbHz) baseline.learn(key, level, t.baselineAlpha)
        }
    }

    private fun updateTime(fix: GnssFix) {
        val offset = fix.timeOffsetMs ?: return
        if (offset > fix.timeToleranceMs) {
            timeBadFixes += 1
            timeGoodFixes = 0
        } else {
            timeGoodFixes += 1
            timeBadFixes = 0
        }
        if (timeBadFixes >= t.timeMismatchConfirmFixes) timeMismatch = true
        if (timeGoodFixes >= t.timeMismatchConfirmFixes) timeMismatch = false
    }

    private fun updateJump(fix: GnssFix) {
        val anchor = jumpAnchor
        if (anchor != null) {
            val reachKm = t.jumpMinKm + t.maxCruiseSpeedMps * (fix.elapsedMs - anchor.elapsedMs) / 1_000_000.0
            if (haversineKm(anchor.position, fix.position) <= reachKm) jumpAnchor = null
            return
        }
        val trusted = trustedFix ?: return
        val seconds = (fix.elapsedMs - trusted.elapsedMs) / 1000.0
        if (seconds <= 0) return
        val km = haversineKm(trusted.position, fix.position)
        if (km > t.jumpMinKm && km * 1000 / seconds > t.maxPlausibleSpeedMps) jumpAnchor = trusted
    }

    private fun updateNetwork(fix: GnssFix) {
        val network = networkFix?.takeIf { abs(fix.elapsedMs - it.elapsedMs) <= t.networkFixMaxAgeMs }
        if (network == null) {
            networkDisagreeSinceMs = null
            networkAgreeSinceMs = null
            networkMismatch = false
            return
        }
        val limitKm = max(t.networkMismatchKm, 3 * ((fix.accuracyM ?: 0.0) + network.accuracyM) / 1000)
        if (haversineKm(network.position, fix.position) > limitKm) {
            networkAgreeSinceMs = null
            networkDisagreeSinceMs = networkDisagreeSinceMs ?: fix.elapsedMs
        } else {
            networkDisagreeSinceMs = null
            networkAgreeSinceMs = networkAgreeSinceMs ?: fix.elapsedMs
        }
        networkMismatch = networkDisagreeSinceMs?.let { fix.elapsedMs - it >= t.networkHoldMs } ?: false
        val agreedLongEnough = networkAgreeSinceMs?.let { fix.elapsedMs - it >= t.networkAgreementClearsJumpMs } ?: false
        if (agreedLongEnough) jumpAnchor = null
    }

    private fun evaluate(now: Long): IntegrityReport {
        val indicators = buildSet {
            latches.values.forEach { add(it.indicator) }
            if (mock) add(Indicator.MOCK_LOCATION)
            if (timeMismatch) add(Indicator.TIME_MISMATCH)
            if (jumpAnchor != null) add(Indicator.POSITION_JUMP)
            if (networkMismatch) add(Indicator.NETWORK_MISMATCH)
            if (osnma.tagFailuresDominate(now)) add(Indicator.OSNMA_TAG_FAILURE)
            if (uniform) add(Indicator.UNIFORM_CN0)
            if (strong) add(Indicator.STRONG_CN0)
        }
        val lastData = listOfNotNull(lastEpochMs, lastFix?.elapsedMs).maxOrNull()
        val supportingConfirmed = supportingSinceMs?.let { now - it >= t.supportingHoldMs } ?: false
        val next = when {
            lastData == null || now - lastData > t.dataStaleMs -> IntegrityState.UNKNOWN
            indicators.any { it.kind == IndicatorKind.SPOOFING } || supportingConfirmed -> IntegrityState.SPOOFED
            indicators.any { it.kind == IndicatorKind.JAMMING } -> IntegrityState.JAMMED
            lastFix?.let { now - it.elapsedMs <= t.fixFreshMs } == true -> IntegrityState.OK
            else -> IntegrityState.NO_FIX
        }
        if (next != state) {
            state = next
            stateSinceMs = now
        }
        val bands = series.map { (key, band) ->
            val w = windows(band)
            BandStatus(key, band.signals, w.recentCn0, w.priorCn0, w.recentAgc, w.priorAgc,
                baseline.usable(key, t.baselineMinSamples))
        }
        val agcAvailable = lastAgcMs?.let { now - it <= t.dataStaleMs } ?: false
        return IntegrityReport(state, indicators, stateSinceMs, lastFix, trustedFix, bands, agcAvailable, osnma.summary(now))
    }
}

private fun meanOf(values: List<Double>, minSamples: Int): Double? {
    val valid = values.filterNot { it.isNaN() }
    return if (valid.size >= minSamples) valid.average() else null
}

private fun standardDeviation(values: List<Double>): Double {
    val mean = values.average()
    return sqrt(values.sumOf { (it - mean) * (it - mean) } / values.size)
}
