package ua.emergencysky.alerts.geo

import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

const val EARTH_RADIUS_KM = 6371.0

data class LatLon(val latitude: Double, val longitude: Double) {
    init {
        require(latitude.isFinite() && latitude in -90.0..90.0) { "invalid latitude $latitude" }
        require(longitude.isFinite() && longitude in -180.0..180.0) { "invalid longitude $longitude" }
    }
}

fun haversineKm(a: LatLon, b: LatLon): Double {
    val lat1 = Math.toRadians(a.latitude)
    val lat2 = Math.toRadians(b.latitude)
    val halfDLat = (lat2 - lat1) / 2
    val halfDLon = Math.toRadians(b.longitude - a.longitude) / 2
    val h = sin(halfDLat) * sin(halfDLat) + cos(lat1) * cos(lat2) * sin(halfDLon) * sin(halfDLon)
    return 2 * EARTH_RADIUS_KM * asin(sqrt(min(1.0, h)))
}

fun initialBearingRad(from: LatLon, to: LatLon): Double {
    val lat1 = Math.toRadians(from.latitude)
    val lat2 = Math.toRadians(to.latitude)
    val dLon = Math.toRadians(to.longitude - from.longitude)
    return atan2(sin(dLon) * cos(lat2), cos(lat1) * sin(lat2) - sin(lat1) * cos(lat2) * cos(dLon))
}
