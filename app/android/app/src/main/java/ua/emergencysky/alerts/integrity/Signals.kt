package ua.emergencysky.alerts.integrity

import kotlin.math.abs
import ua.emergencysky.alerts.geo.LatLon

enum class Constellation(val code: Int, val letter: Char) {
    GPS(1, 'G'),
    SBAS(2, 'S'),
    GLONASS(3, 'R'),
    QZSS(4, 'J'),
    BEIDOU(5, 'C'),
    GALILEO(6, 'E'),
    IRNSS(7, 'I'),
    UNKNOWN(0, '?');

    companion object {
        fun of(code: Int): Constellation = entries.firstOrNull { it.code == code } ?: UNKNOWN
    }
}

enum class Band(val label: String) {
    L1("L1/E1"),
    B1I("B1I"),
    G1("G1"),
    L2("L2"),
    G2("G2"),
    L5("L5/E5a"),
    E5B("E5b"),
    B3("B3"),
    E6("E6"),
    OTHER("?"),
}

private data class BandWindow(val band: Band, val lowHz: Double, val highHz: Double)

private val bandWindows = listOf(
    BandWindow(Band.L1, 1_567.42e6, 1_583.42e6),
    BandWindow(Band.B1I, 1_557.098e6, 1_565.098e6),
    BandWindow(Band.G1, 1_593.0e6, 1_610.0e6),
    BandWindow(Band.L2, 1_221.6e6, 1_233.6e6),
    BandWindow(Band.G2, 1_237.0e6, 1_256.0e6),
    BandWindow(Band.L5, 1_166.45e6, 1_186.45e6),
    BandWindow(Band.E5B, 1_201.14e6, 1_213.14e6),
    BandWindow(Band.B3, 1_264.52e6, 1_272.52e6),
    BandWindow(Band.E6, 1_272.75e6, 1_284.75e6),
)

fun bandOf(carrierHz: Double?): Band {
    if (carrierHz == null || !carrierHz.isFinite() || carrierHz <= 0) return Band.L1
    return bandWindows.firstOrNull { carrierHz >= it.lowHz && carrierHz <= it.highHz }?.band ?: Band.OTHER
}

data class BandKey(val constellation: Constellation, val band: Band) {
    val label: String get() = "${constellation.letter} ${band.label}"
}

data class SatelliteSignal(
    val constellation: Constellation,
    val svid: Int,
    val carrierHz: Double?,
    val cn0DbHz: Double,
    val elevationDeg: Double,
    val usedInFix: Boolean,
) {
    val bandKey: BandKey get() = BandKey(constellation, bandOf(carrierHz))
}

data class AgcReading(val constellation: Constellation, val carrierHz: Double?, val levelDb: Double) {
    val bandKey: BandKey get() = BandKey(constellation, bandOf(carrierHz))
}

data class SignalReading(val constellation: Constellation, val carrierHz: Double?, val cn0DbHz: Double) {
    val bandKey: BandKey get() = BandKey(constellation, bandOf(carrierHz))
}

data class GnssEpoch(val elapsedMs: Long, val signals: List<SignalReading>, val agc: List<AgcReading>)

data class GnssFix(
    val elapsedMs: Long,
    val position: LatLon,
    val accuracyM: Double?,
    val gnssUtcMs: Long,
    val networkUtcMs: Long?,
    val timeToleranceMs: Long,
    val mock: Boolean,
) {
    val timeOffsetMs: Long? get() = networkUtcMs?.let { abs(gnssUtcMs - it) }
}

data class NetworkFix(val elapsedMs: Long, val position: LatLon, val accuracyM: Double)
