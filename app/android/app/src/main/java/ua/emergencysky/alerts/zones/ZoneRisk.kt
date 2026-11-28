package ua.emergencysky.alerts.zones

import kotlin.math.cos
import kotlin.math.sin
import ua.emergencysky.alerts.geo.LatLon
import ua.emergencysky.alerts.geo.haversineKm
import ua.emergencysky.alerts.geo.initialBearingRad

enum class Sensitivity(val key: String, val maxEtaMinutes: Double) {
    SENSITIVE("sensitive", 30.0),
    STANDARD("standard", 15.0),
}

data class EtaMinutes(val lower: Double, val upper: Double) {
    fun scaled(factor: Double) = EtaMinutes(lower * factor, upper * factor)
}

data class ZoneRisk(val zone: Zone, val inside: Boolean, val eta: EtaMinutes?, val alarm: Boolean)

private const val ETA_SPREAD = 0.3

fun ellipseContains(ellipse: Ellipse, point: LatLon): Boolean {
    val distance = haversineKm(ellipse.center, point)
    val angle = initialBearingRad(ellipse.center, point) - Math.toRadians(ellipse.bearingDeg)
    val along = distance * cos(angle) / ellipse.semiMajorKm
    val across = distance * sin(angle) / ellipse.semiMinorKm
    return along * along + across * across <= 1 + 1e-10
}

fun addressEta(zone: Zone, point: LatLon): EtaMinutes? {
    val speed = zone.speedKmh?.takeIf { it.isFinite() && it > 0 } ?: return null
    val minutes = haversineKm(zone.position.latLon, point) / speed * 60
    return EtaMinutes(minutes * (1 - ETA_SPREAD), minutes * (1 + ETA_SPREAD))
}

fun evaluateZone(zone: Zone, point: LatLon, sensitivity: Sensitivity, etaScale: Map<String, Double>): ZoneRisk {
    val inside = ellipseContains(zone.ellipse, point)
    val eta = addressEta(zone, point)
    val scale = etaScale[sensitivity.key]?.takeIf { it.isFinite() && it > 0 } ?: 1.0
    val alarm = inside && eta != null && eta.scaled(scale).upper <= sensitivity.maxEtaMinutes
    return ZoneRisk(zone, inside, eta, alarm)
}
