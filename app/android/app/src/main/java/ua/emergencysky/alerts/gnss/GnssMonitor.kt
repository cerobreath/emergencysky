package ua.emergencysky.alerts.gnss

import android.Manifest
import android.content.Context
import android.location.GnssMeasurementRequest
import android.location.GnssMeasurementsEvent
import android.location.GnssStatus
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import androidx.annotation.RequiresPermission
import androidx.core.content.ContextCompat
import ua.emergencysky.alerts.geo.LatLon
import ua.emergencysky.alerts.integrity.AgcReading
import ua.emergencysky.alerts.integrity.Constellation
import ua.emergencysky.alerts.integrity.GnssEpoch
import ua.emergencysky.alerts.integrity.GnssFix
import ua.emergencysky.alerts.integrity.IntegrityDetector
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.integrity.NetworkFix
import ua.emergencysky.alerts.integrity.SatelliteSignal

private const val AGC_MAX_AGE_MS = 2_000L
private const val NTP_TOLERANCE_MS = 1_000L
private const val AUTO_TIME_TOLERANCE_MS = 10_000L
private const val GNSS_INTERVAL_MS = 1_000L
private const val NETWORK_INTERVAL_MS = 30_000L

private data class NetworkTime(val utcMs: Long, val toleranceMs: Long)

class GnssMonitor(
    private val context: Context,
    private val detector: IntegrityDetector,
    private val onReport: (IntegrityReport) -> Unit,
) {
    private val locationManager = context.getSystemService(LocationManager::class.java)
    private val mainHandler = Handler(Looper.getMainLooper())
    private var agc: List<AgcReading> = emptyList()
    private var agcElapsedMs = 0L

    private val statusCallback = object : GnssStatus.Callback() {
        override fun onSatelliteStatusChanged(status: GnssStatus) {
            val now = SystemClock.elapsedRealtime()
            val satellites = (0 until status.satelliteCount).map { index ->
                SatelliteSignal(
                    constellation = Constellation.of(status.getConstellationType(index)),
                    svid = status.getSvid(index),
                    carrierHz = if (status.hasCarrierFrequencyHz(index)) status.getCarrierFrequencyHz(index).toDouble() else null,
                    cn0DbHz = status.getCn0DbHz(index).toDouble(),
                    elevationDeg = status.getElevationDegrees(index).toDouble(),
                    usedInFix = status.usedInFix(index),
                )
            }
            val readings = if (now - agcElapsedMs <= AGC_MAX_AGE_MS) agc else emptyList()
            onReport(detector.onEpoch(GnssEpoch(now, satellites, readings)))
        }
    }

    private val measurementsCallback = object : GnssMeasurementsEvent.Callback() {
        override fun onGnssMeasurementsReceived(event: GnssMeasurementsEvent) {
            agc = agcReadings(event)
            agcElapsedMs = SystemClock.elapsedRealtime()
        }
    }

    private val gnssListener = LocationListener { location -> onReport(detector.onFix(location.toFix())) }

    private val networkListener = LocationListener { location ->
        detector.onNetworkFix(
            NetworkFix(location.elapsedRealtimeNanos / 1_000_000, LatLon(location.latitude, location.longitude),
                if (location.hasAccuracy()) location.accuracy.toDouble() else 5_000.0),
        )
    }

    @RequiresPermission(Manifest.permission.ACCESS_FINE_LOCATION)
    fun start() {
        val executor = ContextCompat.getMainExecutor(context)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            locationManager.registerGnssStatusCallback(executor, statusCallback)
        } else {
            locationManager.registerGnssStatusCallback(statusCallback, mainHandler)
        }
        when {
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
                locationManager.registerGnssMeasurementsCallback(GnssMeasurementRequest.Builder().build(), executor, measurementsCallback)
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.R ->
                locationManager.registerGnssMeasurementsCallback(executor, measurementsCallback)
            else -> locationManager.registerGnssMeasurementsCallback(measurementsCallback, mainHandler)
        }
        locationManager.requestLocationUpdates(LocationManager.GPS_PROVIDER, GNSS_INTERVAL_MS, 0f, gnssListener, Looper.getMainLooper())
        if (LocationManager.NETWORK_PROVIDER in locationManager.allProviders) {
            locationManager.requestLocationUpdates(LocationManager.NETWORK_PROVIDER, NETWORK_INTERVAL_MS, 0f, networkListener, Looper.getMainLooper())
        }
    }

    fun stop() {
        locationManager.removeUpdates(gnssListener)
        locationManager.removeUpdates(networkListener)
        locationManager.unregisterGnssStatusCallback(statusCallback)
        locationManager.unregisterGnssMeasurementsCallback(measurementsCallback)
    }

    private fun Location.toFix(): GnssFix {
        val elapsedMs = elapsedRealtimeNanos / 1_000_000
        val network = networkTimeAt(elapsedMs)
        return GnssFix(
            elapsedMs = elapsedMs,
            position = LatLon(latitude, longitude),
            accuracyM = if (hasAccuracy()) accuracy.toDouble() else null,
            gnssUtcMs = time,
            networkUtcMs = network?.utcMs,
            timeToleranceMs = network?.toleranceMs ?: NTP_TOLERANCE_MS,
            mock = isMockCompat(),
        )
    }

    private fun networkTimeAt(elapsedMs: Long): NetworkTime? {
        val age = SystemClock.elapsedRealtime() - elapsedMs
        val ntpNow = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            runCatching { SystemClock.currentNetworkTimeClock().millis() }.getOrNull()
        } else {
            null
        }
        if (ntpNow != null) return NetworkTime(ntpNow - age, NTP_TOLERANCE_MS)
        val autoTime = Settings.Global.getInt(context.contentResolver, Settings.Global.AUTO_TIME, 0) == 1
        return if (autoTime) NetworkTime(System.currentTimeMillis() - age, AUTO_TIME_TOLERANCE_MS) else null
    }
}

private fun Location.isMockCompat(): Boolean =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) isMock else @Suppress("DEPRECATION") isFromMockProvider

private fun agcReadings(event: GnssMeasurementsEvent): List<AgcReading> {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
        val controls = event.gnssAutomaticGainControls.map {
            AgcReading(Constellation.of(it.constellationType), it.carrierFrequencyHz.toDouble(), it.levelDb)
        }
        if (controls.isNotEmpty()) return controls
    }
    @Suppress("DEPRECATION")
    return event.measurements.filter { it.hasAutomaticGainControlLevelDb() }.map {
        AgcReading(
            Constellation.of(it.constellationType),
            if (it.hasCarrierFrequencyHz()) it.carrierFrequencyHz.toDouble() else null,
            it.automaticGainControlLevelDb,
        )
    }
}
