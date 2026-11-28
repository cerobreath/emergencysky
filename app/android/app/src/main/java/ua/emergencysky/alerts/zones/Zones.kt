package ua.emergencysky.alerts.zones

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import ua.emergencysky.alerts.geo.LatLon

const val ZONE_SCHEMA = "emergencysky.zones.v1"

@Serializable
data class ZoneDocument(
    val schema: String,
    @SerialName("generated_utc") val generatedUtc: String,
    @SerialName("eta_scale") val etaScale: Map<String, Double> = emptyMap(),
    val zones: List<Zone>,
)

@Serializable
data class Zone(
    @SerialName("warning_id") val warningId: String,
    @SerialName("track_id") val trackId: Long,
    @SerialName("updated_utc") val updatedUtc: String,
    val threat: String,
    val position: Position,
    @SerialName("speed_kmh") val speedKmh: Double? = null,
    @SerialName("heading_deg") val headingDeg: Double? = null,
    val ellipse: Ellipse,
    @SerialName("horizon_min") val horizonMin: Int = 15,
)

@Serializable
data class Position(
    @SerialName("latitude_deg") val latitudeDeg: Double,
    @SerialName("longitude_deg") val longitudeDeg: Double,
) {
    val latLon: LatLon get() = LatLon(latitudeDeg, longitudeDeg)
}

@Serializable
data class Ellipse(
    @SerialName("latitude_deg") val latitudeDeg: Double,
    @SerialName("longitude_deg") val longitudeDeg: Double,
    @SerialName("semi_major_km") val semiMajorKm: Double,
    @SerialName("semi_minor_km") val semiMinorKm: Double,
    @SerialName("bearing_deg") val bearingDeg: Double,
) {
    val center: LatLon get() = LatLon(latitudeDeg, longitudeDeg)
}

class UnsupportedZoneSchema(schema: String) : IllegalArgumentException("unsupported zone feed schema $schema")

private val feedJson = Json { ignoreUnknownKeys = true }

fun parseZoneDocument(body: String): ZoneDocument {
    val document = feedJson.decodeFromString(ZoneDocument.serializer(), body)
    if (document.schema != ZONE_SCHEMA) throw UnsupportedZoneSchema(document.schema)
    return document
}
