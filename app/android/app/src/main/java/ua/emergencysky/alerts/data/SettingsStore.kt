package ua.emergencysky.alerts.data

import android.content.Context
import androidx.core.content.edit
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import ua.emergencysky.alerts.geo.LatLon
import ua.emergencysky.alerts.location.PinnedPoint
import ua.emergencysky.alerts.zones.Sensitivity

class SettingsStore(context: Context) {
    private val prefs = context.getSharedPreferences("emergencysky", Context.MODE_PRIVATE)

    private val feedUrlState = MutableStateFlow(prefs.getString(FEED_URL, "").orEmpty())
    private val sensitivityState = MutableStateFlow(
        Sensitivity.entries.firstOrNull { it.key == prefs.getString(SENSITIVITY, null) } ?: Sensitivity.STANDARD,
    )
    private val manualState = MutableStateFlow(readPoint(MANUAL_POINT))
    private val lastTrustedState = MutableStateFlow(readPoint(LAST_TRUSTED_POINT))
    private val osnmaState = MutableStateFlow(prefs.getBoolean(OSNMA_ENABLED, true))

    val feedUrl: StateFlow<String> = feedUrlState.asStateFlow()
    val sensitivity: StateFlow<Sensitivity> = sensitivityState.asStateFlow()
    val manualPoint: StateFlow<PinnedPoint?> = manualState.asStateFlow()
    val lastTrustedPoint: StateFlow<PinnedPoint?> = lastTrustedState.asStateFlow()
    val osnmaEnabled: StateFlow<Boolean> = osnmaState.asStateFlow()

    var agcBaseline: String?
        get() = prefs.getString(AGC_BASELINE, null)
        set(value) = prefs.edit { putString(AGC_BASELINE, value) }

    fun setFeedUrl(url: String) {
        val trimmed = url.trim()
        prefs.edit { putString(FEED_URL, trimmed) }
        feedUrlState.value = trimmed
    }

    fun setSensitivity(sensitivity: Sensitivity) {
        prefs.edit { putString(SENSITIVITY, sensitivity.key) }
        sensitivityState.value = sensitivity
    }

    fun setOsnmaEnabled(enabled: Boolean) {
        prefs.edit { putBoolean(OSNMA_ENABLED, enabled) }
        osnmaState.value = enabled
    }

    fun pinManualPoint(position: LatLon, wallMs: Long = System.currentTimeMillis()) {
        val point = PinnedPoint(position, wallMs)
        writePoint(MANUAL_POINT, point)
        manualState.value = point
    }

    fun clearManualPoint() {
        prefs.edit { remove(MANUAL_POINT) }
        manualState.value = null
    }

    fun recordTrustedPoint(point: PinnedPoint) {
        writePoint(LAST_TRUSTED_POINT, point)
        lastTrustedState.value = point
    }

    private fun readPoint(key: String): PinnedPoint? {
        val parts = prefs.getString(key, null)?.split(";")?.takeIf { it.size == 3 } ?: return null
        val latitude = parts[0].toDoubleOrNull() ?: return null
        val longitude = parts[1].toDoubleOrNull() ?: return null
        val wallMs = parts[2].toLongOrNull() ?: return null
        return runCatching { PinnedPoint(LatLon(latitude, longitude), wallMs) }.getOrNull()
    }

    private fun writePoint(key: String, point: PinnedPoint) = prefs.edit {
        putString(key, "${point.position.latitude};${point.position.longitude};${point.wallMs}")
    }

    private companion object {
        const val FEED_URL = "feed_url"
        const val SENSITIVITY = "sensitivity"
        const val MANUAL_POINT = "manual_point"
        const val LAST_TRUSTED_POINT = "last_trusted_point"
        const val AGC_BASELINE = "agc_baseline"
        const val OSNMA_ENABLED = "osnma_enabled"
    }
}
