package ua.emergencysky.alerts.location

import ua.emergencysky.alerts.geo.LatLon
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.integrity.IntegrityState

private const val NETWORK_FRESH_MS = 300_000L
private const val NETWORK_MAX_ACCURACY_M = 5_000.0

enum class LocationSource { GNSS, LAST_TRUSTED_FIX, MANUAL, NETWORK, NONE }

enum class LocationNotice { NONE, INTERFERENCE_PICK, INTERFERENCE_USING_MANUAL, INTERFERENCE_USING_NETWORK, NO_LOCATION }

data class PinnedPoint(val position: LatLon, val wallMs: Long)

data class NetworkPoint(val position: LatLon, val wallMs: Long, val accuracyM: Double) {
    fun usableAt(nowWallMs: Long): Boolean = nowWallMs - wallMs <= NETWORK_FRESH_MS && accuracyM <= NETWORK_MAX_ACCURACY_M
}

data class AlertLocation(
    val position: LatLon?,
    val source: LocationSource,
    val notice: LocationNotice,
    val wallMs: Long?,
    val accuracyM: Double? = null,
) {
    val alarmsAllowed: Boolean get() = position != null
}

fun resolveAlertLocation(
    report: IntegrityReport,
    manual: PinnedPoint?,
    lastTrusted: PinnedPoint?,
    network: NetworkPoint? = null,
    nowWallMs: Long = 0,
): AlertLocation {
    val freshNetwork = network?.takeIf { it.usableAt(nowWallMs) }
    if (report.interference) {
        return when {
            manual != null ->
                AlertLocation(manual.position, LocationSource.MANUAL, LocationNotice.INTERFERENCE_USING_MANUAL, manual.wallMs)
            freshNetwork != null -> freshNetwork.toAlertLocation(LocationNotice.INTERFERENCE_USING_NETWORK)
            else -> AlertLocation(null, LocationSource.NONE, LocationNotice.INTERFERENCE_PICK, null)
        }
    }
    val live = report.trustedFix
    if (report.state == IntegrityState.OK && live != null && live == report.lastFix) {
        return AlertLocation(live.position, LocationSource.GNSS, LocationNotice.NONE, lastTrusted?.wallMs)
    }
    val candidates = listOfNotNull(
        manual?.let { AlertLocation(it.position, LocationSource.MANUAL, LocationNotice.NONE, it.wallMs) },
        lastTrusted?.let { AlertLocation(it.position, LocationSource.LAST_TRUSTED_FIX, LocationNotice.NONE, it.wallMs) },
        freshNetwork?.toAlertLocation(LocationNotice.NONE),
    )
    return candidates.maxByOrNull { it.wallMs ?: Long.MIN_VALUE }
        ?: AlertLocation(null, LocationSource.NONE, LocationNotice.NO_LOCATION, null)
}

private fun NetworkPoint.toAlertLocation(notice: LocationNotice) =
    AlertLocation(position, LocationSource.NETWORK, notice, wallMs, accuracyM)
