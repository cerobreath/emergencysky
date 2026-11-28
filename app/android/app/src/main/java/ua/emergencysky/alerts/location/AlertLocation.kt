package ua.emergencysky.alerts.location

import ua.emergencysky.alerts.geo.LatLon
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.integrity.IntegrityState

enum class LocationSource { GNSS, LAST_TRUSTED_FIX, MANUAL, NONE }

enum class LocationNotice { NONE, INTERFERENCE_PICK, INTERFERENCE_USING_MANUAL, NO_LOCATION }

data class PinnedPoint(val position: LatLon, val wallMs: Long)

data class AlertLocation(
    val position: LatLon?,
    val source: LocationSource,
    val notice: LocationNotice,
    val wallMs: Long?,
) {
    val alarmsAllowed: Boolean get() = position != null
}

fun resolveAlertLocation(report: IntegrityReport, manual: PinnedPoint?, lastTrusted: PinnedPoint?): AlertLocation {
    if (report.interference) {
        return if (manual != null) {
            AlertLocation(manual.position, LocationSource.MANUAL, LocationNotice.INTERFERENCE_USING_MANUAL, manual.wallMs)
        } else {
            AlertLocation(null, LocationSource.NONE, LocationNotice.INTERFERENCE_PICK, null)
        }
    }
    val live = report.trustedFix
    if (report.state == IntegrityState.OK && live != null && live == report.lastFix) {
        return AlertLocation(live.position, LocationSource.GNSS, LocationNotice.NONE, lastTrusted?.wallMs)
    }
    val newest = listOfNotNull(manual, lastTrusted).maxByOrNull { it.wallMs }
        ?: return AlertLocation(null, LocationSource.NONE, LocationNotice.NO_LOCATION, null)
    val source = if (newest === manual) LocationSource.MANUAL else LocationSource.LAST_TRUSTED_FIX
    return AlertLocation(newest.position, source, LocationNotice.NONE, newest.wallMs)
}
