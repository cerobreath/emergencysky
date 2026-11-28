package ua.emergencysky.alerts.gnss

import android.Manifest
import android.content.Context
import android.location.GnssClock
import android.location.GnssMeasurementRequest
import android.location.GnssMeasurementsEvent
import android.location.GnssNavigationMessage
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
import kotlin.math.abs
import kotlin.math.roundToLong
import ua.emergencysky.alerts.geo.LatLon
import ua.emergencysky.alerts.integrity.AgcReading
import ua.emergencysky.alerts.integrity.Constellation
import ua.emergencysky.alerts.integrity.GnssEpoch
import ua.emergencysky.alerts.integrity.GnssFix
import ua.emergencysky.alerts.integrity.IntegrityDetector
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.integrity.NetworkFix
import ua.emergencysky.alerts.integrity.SatelliteSignal
import ua.emergencysky.alerts.integrity.SignalReading
import ua.emergencysky.alerts.location.NetworkPoint

private const val NTP_TOLERANCE_MS = 1_000L
private const val AUTO_TIME_TOLERANCE_MS = 10_000L
private const val GNSS_INTERVAL_MS = 1_000L
private const val NETWORK_INTERVAL_MS = 30_000L
private const val UNKNOWN_NETWORK_ACCURACY_M = 5_000.0

private const val TIME_ANCHOR_MAX_AGE_MS = 5_000L
private const val TIME_CHECK_MAX_AGE_MS = 60_000L

private data class NetworkTime(val utcMs: Long, val toleranceMs: Long)

data class OsnmaPipeline(
    val enabled: Boolean,
    val navigationMessagesSupported: Boolean?,
    val pagesFed: Int,
    val pagesSkipped: Int,
    val pagesWithoutCheckedTime: Int,
)

class GnssMonitor(
    private val context: Context,
    private val detector: IntegrityDetector,
    private val osnmaFeeder: GalileoOsnmaFeeder?,
    private val onReport: (IntegrityReport) -> Unit,
    private val onNetworkPoint: (NetworkPoint) -> Unit = {},
    private val onOsnmaPipeline: (OsnmaPipeline) -> Unit = {},
) {
    private val locationManager = context.getSystemService(LocationManager::class.java)
    private val mainHandler = Handler(Looper.getMainLooper())
    private var gpsTimeAnchor: GpsTimeAnchor? = null
    private var timeCheckedAtMs: Long? = null
    private var pagesWithoutCheckedTime = 0

    private val statusCallback = object : GnssStatus.Callback() {
        override fun onSatelliteStatusChanged(status: GnssStatus) {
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
            onReport(detector.onSatelliteStatus(SystemClock.elapsedRealtime(), satellites))
        }
    }

    private val measurementsCallback = object : GnssMeasurementsEvent.Callback() {
        override fun onGnssMeasurementsReceived(event: GnssMeasurementsEvent) {
            event.clock.toGpsTimeAnchor()?.let { gpsTimeAnchor = it }
            onReport(detector.onEpoch(GnssEpoch(SystemClock.elapsedRealtime(), signalReadings(event), agcReadings(event))))
        }
    }

    private val navigationCallback = object : GnssNavigationMessage.Callback() {
        override fun onGnssNavigationMessageReceived(message: GnssNavigationMessage) {
            if (message.type == GnssNavigationMessage.TYPE_GAL_I) onGalileoInav(message)
        }
    }

    private val gnssListener = LocationListener { location -> onReport(detector.onFix(location.toFix())) }

    private val networkListener = LocationListener { location ->
        val position = LatLon(location.latitude, location.longitude)
        val accuracyM = if (location.hasAccuracy()) location.accuracy.toDouble() else UNKNOWN_NETWORK_ACCURACY_M
        detector.onNetworkFix(NetworkFix(location.elapsedRealtimeNanos / 1_000_000, position, accuracyM))
        onNetworkPoint(NetworkPoint(position, location.time, accuracyM))
    }

    @RequiresPermission(Manifest.permission.ACCESS_FINE_LOCATION)
    fun start() {
        val executor = ContextCompat.getMainExecutor(context)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            locationManager.registerGnssStatusCallback(executor, statusCallback)
        } else {
            locationManager.registerGnssStatusCallback(statusCallback, mainHandler)
        }
        val fullTracking = osnmaFeeder != null
        when {
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
                locationManager.registerGnssMeasurementsCallback(
                    GnssMeasurementRequest.Builder().setFullTracking(fullTracking).build(), executor, measurementsCallback,
                )
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.R ->
                locationManager.registerGnssMeasurementsCallback(executor, measurementsCallback)
            else -> locationManager.registerGnssMeasurementsCallback(measurementsCallback, mainHandler)
        }
        locationManager.requestLocationUpdates(LocationManager.GPS_PROVIDER, GNSS_INTERVAL_MS, 0f, gnssListener, Looper.getMainLooper())
        if (LocationManager.NETWORK_PROVIDER in locationManager.allProviders) {
            locationManager.requestLocationUpdates(LocationManager.NETWORK_PROVIDER, NETWORK_INTERVAL_MS, 0f, networkListener, Looper.getMainLooper())
        }
        if (osnmaFeeder != null) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                locationManager.registerGnssNavigationMessageCallback(executor, navigationCallback)
            } else {
                locationManager.registerGnssNavigationMessageCallback(navigationCallback, mainHandler)
            }
        }
        publishOsnmaPipeline()
    }

    fun stop() {
        locationManager.removeUpdates(gnssListener)
        locationManager.removeUpdates(networkListener)
        locationManager.unregisterGnssStatusCallback(statusCallback)
        locationManager.unregisterGnssMeasurementsCallback(measurementsCallback)
        if (osnmaFeeder != null) locationManager.unregisterGnssNavigationMessageCallback(navigationCallback)
    }

    private fun onGalileoInav(message: GnssNavigationMessage) {
        val feeder = osnmaFeeder ?: return
        val now = SystemClock.elapsedRealtime()
        val anchor = gpsTimeAnchor?.takeIf { now - it.elapsedMs <= TIME_ANCHOR_MAX_AGE_MS }
        val timeChecked = timeCheckedAtMs?.let { now - it <= TIME_CHECK_MAX_AGE_MS } ?: false
        if (anchor == null || !timeChecked) {
            pagesWithoutCheckedTime += 1
            publishOsnmaPipeline()
            return
        }
        val parityPassed = message.status == GnssNavigationMessage.STATUS_PARITY_PASSED
        val verdict = feeder.onInavPage(message.data, message.svid, parityPassed, inavPageStart(anchor.gpsNanosAt(now)))
        if (verdict == PageVerdict.FED) onReport(detector.onOsnma(feeder.observation(now)))
        publishOsnmaPipeline()
    }

    private fun publishOsnmaPipeline() {
        val supported = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            locationManager.gnssCapabilities.hasNavigationMessages()
        } else {
            null
        }
        onOsnmaPipeline(
            OsnmaPipeline(
                enabled = osnmaFeeder != null,
                navigationMessagesSupported = supported,
                pagesFed = osnmaFeeder?.pagesFed ?: 0,
                pagesSkipped = osnmaFeeder?.pagesSkipped ?: 0,
                pagesWithoutCheckedTime = pagesWithoutCheckedTime,
            ),
        )
    }

    private fun Location.toFix(): GnssFix {
        val elapsedMs = elapsedRealtimeNanos / 1_000_000
        val network = networkTimeAt(elapsedMs)
        if (network != null && abs(time - network.utcMs) <= network.toleranceMs) timeCheckedAtMs = elapsedMs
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

private fun GnssClock.toGpsTimeAnchor(): GpsTimeAnchor? {
    if (!hasFullBiasNanos()) return null
    val bias = if (hasBiasNanos()) biasNanos.roundToLong() else 0L
    val elapsedMs = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && hasElapsedRealtimeNanos()) {
        elapsedRealtimeNanos / 1_000_000
    } else {
        SystemClock.elapsedRealtime()
    }
    return GpsTimeAnchor(elapsedMs, timeNanos - fullBiasNanos - bias)
}

private fun Location.isMockCompat(): Boolean =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) isMock else @Suppress("DEPRECATION") isFromMockProvider

private fun signalReadings(event: GnssMeasurementsEvent): List<SignalReading> = event.measurements.map {
    SignalReading(
        Constellation.of(it.constellationType),
        if (it.hasCarrierFrequencyHz()) it.carrierFrequencyHz.toDouble() else null,
        it.cn0DbHz,
    )
}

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
