package ua.emergencysky.alerts.service

import android.Manifest
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import ua.emergencysky.alerts.app.AppGraph
import ua.emergencysky.alerts.app.GuardStatus
import ua.emergencysky.alerts.feed.FeedClient
import ua.emergencysky.alerts.feed.FeedState
import ua.emergencysky.alerts.feed.zonesUrl
import ua.emergencysky.alerts.geo.haversineKm
import ua.emergencysky.alerts.gnss.GalileoOsnmaFeeder
import ua.emergencysky.alerts.gnss.GnssMonitor
import ua.emergencysky.alerts.integrity.AgcBaseline
import ua.emergencysky.alerts.integrity.GnssFix
import ua.emergencysky.alerts.integrity.IntegrityDetector
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.integrity.IntegrityState
import ua.emergencysky.alerts.location.LocationNotice
import ua.emergencysky.alerts.location.PinnedPoint
import ua.emergencysky.alerts.location.NetworkPoint
import ua.emergencysky.alerts.location.resolveAlertLocation
import ua.emergencysky.alerts.zones.AlarmBook
import ua.emergencysky.alerts.zones.evaluateZone

private const val FEED_INTERVAL_MS = 10_000L
private const val TICK_MS = 1_000L
private const val BASELINE_SAVE_MS = 60_000L
private const val TRUSTED_SAVE_MS = 30_000L
private const val TRUSTED_SAVE_KM = 0.2

class GuardService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val settings get() = AppGraph.settings
    private val book = AlarmBook()
    private lateinit var notifier: Notifier
    private var detector: IntegrityDetector? = null
    private var monitor: GnssMonitor? = null
    private var baselineSavedAtMs = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        notifier = Notifier(this).also { it.ensureChannels() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_CONFIRM_LAST_FIX -> settings.lastTrustedPoint.value?.let { settings.pinManualPoint(it.position) }
        }
        if (monitor == null && !begin()) {
            stopSelf()
            return START_NOT_STICKY
        }
        refresh()
        return START_STICKY
    }

    override fun onDestroy() {
        scope.cancel()
        monitor?.stop()
        detector?.let { settings.agcBaseline = it.baseline.encode() }
        notifier.cancelLocationNotice()
        GuardStatus.running.value = false
        GuardStatus.osnma.value = null
        GuardStatus.network.value = null
        super.onDestroy()
    }

    private fun begin(): Boolean {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            return false
        }
        val notification = notifier.service(GuardStatus.integrity.value, GuardStatus.location.value, GuardStatus.feed.value,
            System.currentTimeMillis())
        val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
        val started = runCatching { ServiceCompat.startForeground(this, SERVICE_NOTIFICATION_ID, notification, type) }
        if (started.isFailure) return false
        this.detector = IntegrityDetector(baseline = AgcBaseline.decode(settings.agcBaseline))
        startMonitor(settings.osnmaEnabled.value)
        GuardStatus.running.value = true
        scope.launch { pollFeed() }
        scope.launch { tick() }
        scope.launch {
            settings.osnmaEnabled.drop(1).collect { enabled -> if (!startMonitor(enabled)) stopSelf() }
        }
        scope.launch {
            combine(settings.manualPoint, settings.lastTrustedPoint, settings.sensitivity, GuardStatus.feed) { _, _, _, _ -> }
                .collect { refresh() }
        }
        return true
    }

    private fun startMonitor(osnma: Boolean): Boolean {
        val detector = detector ?: return false
        monitor?.stop()
        monitor = null
        GuardStatus.osnma.value = null
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            return false
        }
        val feeder = if (osnma) GalileoOsnmaFeeder() else null
        monitor = GnssMonitor(this, detector, feeder, ::onReport, ::onNetworkPoint) { GuardStatus.osnma.value = it }.also { it.start() }
        return true
    }

    private fun onReport(report: IntegrityReport) {
        GuardStatus.integrity.value = report
        val trusted = report.trustedFix
        if (report.state == IntegrityState.OK && trusted != null && trusted == report.lastFix) recordTrusted(trusted)
        refresh()
    }

    private fun onNetworkPoint(point: NetworkPoint) {
        GuardStatus.network.value = point
        refresh()
    }

    private fun recordTrusted(fix: GnssFix) {
        val now = System.currentTimeMillis()
        val previous = settings.lastTrustedPoint.value
        val stale = previous == null || now - previous.wallMs >= TRUSTED_SAVE_MS ||
            haversineKm(previous.position, fix.position) > TRUSTED_SAVE_KM
        if (stale) settings.recordTrustedPoint(PinnedPoint(fix.position, now))
    }

    private suspend fun tick() {
        while (scope.isActive) {
            val detector = detector ?: return
            GuardStatus.integrity.value = detector.report(SystemClock.elapsedRealtime())
            refresh()
            val now = SystemClock.elapsedRealtime()
            if (now - baselineSavedAtMs >= BASELINE_SAVE_MS) {
                settings.agcBaseline = detector.baseline.encode()
                baselineSavedAtMs = now
            }
            delay(TICK_MS)
        }
    }

    private suspend fun pollFeed() {
        var client: FeedClient? = null
        var clientUrl = ""
        while (scope.isActive) {
            val base = settings.feedUrl.value
            if (base.isBlank()) {
                GuardStatus.feed.value = FeedState(lastError = "адресу сервера тривог не задано")
            } else {
                val url = zonesUrl(base)
                if (url != clientUrl) {
                    client = FeedClient(url)
                    clientUrl = url
                    GuardStatus.feed.value = FeedState()
                }
                val fetching = client ?: FeedClient(url)
                val result = withContext(Dispatchers.IO) { runCatching { fetching.fetch() } }
                GuardStatus.feed.value = result.fold(
                    onSuccess = { FeedState(it, System.currentTimeMillis(), null) },
                    onFailure = { GuardStatus.feed.value.copy(lastError = it.message ?: it.javaClass.simpleName) },
                )
            }
            delay(FEED_INTERVAL_MS)
        }
    }

    private fun refresh() {
        if (monitor == null) return
        val report = GuardStatus.integrity.value
        val lastTrusted = settings.lastTrustedPoint.value
        val location = resolveAlertLocation(report, settings.manualPoint.value, lastTrusted, GuardStatus.network.value,
            System.currentTimeMillis())
        GuardStatus.location.value = location
        val canConfirm = lastTrusted != null && location.notice == LocationNotice.INTERFERENCE_PICK
        notifier.locationNotice(location, report, canConfirm)
        val feed = GuardStatus.feed.value
        val document = feed.document
        val position = location.position
        val now = System.currentTimeMillis()
        if (document == null || position == null) {
            GuardStatus.risks.value = emptyList()
        } else {
            val risks = document.zones.map { evaluateZone(it, position, settings.sensitivity.value, document.etaScale) }
            GuardStatus.risks.value = risks
            if (feed.isFresh(now)) book.reconcile(risks).forEach { notifier.apply(it, location) }
        }
        notifier.refreshService(report, location, feed, now)
    }

    companion object {
        const val ACTION_STOP = "ua.emergencysky.alerts.action.STOP"
        const val ACTION_CONFIRM_LAST_FIX = "ua.emergencysky.alerts.action.CONFIRM_LAST_FIX"

        fun start(context: Context) {
            ContextCompat.startForegroundService(context, Intent(context, GuardService::class.java))
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, GuardService::class.java))
        }
    }
}
