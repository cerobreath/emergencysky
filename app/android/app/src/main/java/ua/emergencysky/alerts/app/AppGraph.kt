package ua.emergencysky.alerts.app

import android.app.Application
import kotlinx.coroutines.flow.MutableStateFlow
import org.maplibre.android.MapLibre
import ua.emergencysky.alerts.data.SettingsStore
import ua.emergencysky.alerts.feed.FeedState
import ua.emergencysky.alerts.gnss.OsnmaPipeline
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.location.AlertLocation
import ua.emergencysky.alerts.location.LocationNotice
import ua.emergencysky.alerts.location.LocationSource
import ua.emergencysky.alerts.location.NetworkPoint
import ua.emergencysky.alerts.zones.ZoneRisk

object AppGraph {
    lateinit var settings: SettingsStore
        private set

    fun init(application: Application) {
        settings = SettingsStore(application)
    }
}

object GuardStatus {
    val running = MutableStateFlow(false)
    val integrity = MutableStateFlow(IntegrityReport.INITIAL)
    val location = MutableStateFlow(AlertLocation(null, LocationSource.NONE, LocationNotice.NO_LOCATION, null))
    val feed = MutableStateFlow(FeedState())
    val risks = MutableStateFlow<List<ZoneRisk>>(emptyList())
    val osnma = MutableStateFlow<OsnmaPipeline?>(null)
    val network = MutableStateFlow<NetworkPoint?>(null)
}

class EmergencySkyApp : Application() {
    override fun onCreate() {
        super.onCreate()
        MapLibre.getInstance(this)
        AppGraph.init(this)
    }
}
