package ua.emergencysky.alerts.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import ua.emergencysky.alerts.R
import ua.emergencysky.alerts.feed.FeedState
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.location.AlertLocation
import ua.emergencysky.alerts.location.LocationNotice
import ua.emergencysky.alerts.ui.MainActivity
import ua.emergencysky.alerts.ui.Texts
import ua.emergencysky.alerts.zones.AlarmAction
import ua.emergencysky.alerts.zones.ZoneRisk

const val SERVICE_NOTIFICATION_ID = 1
private const val LOCATION_NOTIFICATION_ID = 2
private const val CHANNEL_GUARD = "guard"
private const val CHANNEL_ALARM = "threat_alarm"
private const val CHANNEL_LOCATION = "location_warning"
private val ALARM_VIBRATION = longArrayOf(0, 800, 400, 800, 400, 800)

class Notifier(private val context: Context) {
    private val manager = NotificationManagerCompat.from(context)
    private var serviceText: String? = null
    private var shownNotice: Pair<LocationNotice, Boolean>? = null

    fun ensureChannels() {
        val system = context.getSystemService(NotificationManager::class.java)
        val alarmAudio = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ALARM)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()
        system.createNotificationChannels(listOf(
            NotificationChannel(CHANNEL_GUARD, "Захист увімкнено", NotificationManager.IMPORTANCE_LOW),
            NotificationChannel(CHANNEL_ALARM, "Загроза для твого місця", NotificationManager.IMPORTANCE_HIGH).apply {
                setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM), alarmAudio)
                enableVibration(true)
                vibrationPattern = ALARM_VIBRATION
            },
            NotificationChannel(CHANNEL_LOCATION, "Стан GNSS і місце", NotificationManager.IMPORTANCE_DEFAULT).apply {
                setSound(null, null)
                enableVibration(false)
            },
        ))
    }

    fun service(report: IntegrityReport, location: AlertLocation, feed: FeedState, nowWallMs: Long): Notification {
        serviceText = serviceLine(report, location, feed, nowWallMs)
        return NotificationCompat.Builder(context, CHANNEL_GUARD)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(Texts.APP)
            .setContentText(serviceText)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(openApp(pick = false))
            .addAction(0, "Вимкнути", serviceAction(GuardService.ACTION_STOP, 10))
            .build()
    }

    fun refreshService(report: IntegrityReport, location: AlertLocation, feed: FeedState, nowWallMs: Long) {
        if (serviceLine(report, location, feed, nowWallMs) == serviceText) return
        post(SERVICE_NOTIFICATION_ID, service(report, location, feed, nowWallMs))
    }

    fun locationNotice(location: AlertLocation, report: IntegrityReport, canConfirmLastFix: Boolean) {
        val needsAction = location.notice == LocationNotice.INTERFERENCE_PICK || location.notice == LocationNotice.NO_LOCATION
        if (!needsAction) {
            if (shownNotice != null) manager.cancel(LOCATION_NOTIFICATION_ID)
            shownNotice = null
            return
        }
        val key = location.notice to canConfirmLastFix
        if (key == shownNotice) return
        shownNotice = key
        val builder = NotificationCompat.Builder(context, CHANNEL_LOCATION)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(Texts.noticeTitle(location.notice, report.state))
            .setContentText(Texts.noticeBody(location.notice))
            .setStyle(NotificationCompat.BigTextStyle().bigText(Texts.noticeBody(location.notice)))
            .setCategory(NotificationCompat.CATEGORY_STATUS)
            .setOngoing(true)
            .setContentIntent(openApp(pick = true))
            .addAction(0, "Обрати на мапі", openApp(pick = true))
        if (canConfirmLastFix) builder.addAction(0, "Я там же, де була остання позиція", serviceAction(GuardService.ACTION_CONFIRM_LAST_FIX, 11))
        post(LOCATION_NOTIFICATION_ID, builder.build())
    }

    fun apply(action: AlarmAction, location: AlertLocation) {
        val id = 1_000 + (action.warningId.hashCode() and 0xFFFFF)
        val builder = when (action) {
            is AlarmAction.Raise -> alarm(action.risk, location, revision = false)
            is AlarmAction.Revise -> alarm(action.risk, location, revision = true)
            is AlarmAction.Clear -> NotificationCompat.Builder(context, CHANNEL_ALARM)
                .setContentTitle(Texts.clearTitle(action.reason))
                .setContentText(Texts.CLEAR_BODY)
                .setOnlyAlertOnce(true)
                .setSilent(true)
        }
        post(id, builder.setSmallIcon(R.drawable.ic_notification).setAutoCancel(true).setContentIntent(openApp(pick = false)).build())
    }

    private fun alarm(risk: ZoneRisk, location: AlertLocation, revision: Boolean) =
        NotificationCompat.Builder(context, CHANNEL_ALARM)
            .setContentTitle(Texts.alarmTitle(risk.zone.threat, risk.eta))
            .setContentText(Texts.alarmBody(location.source))
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setOnlyAlertOnce(revision)

    fun cancelLocationNotice() {
        manager.cancel(LOCATION_NOTIFICATION_ID)
        shownNotice = null
    }

    private fun post(id: Int, notification: Notification) {
        if (manager.areNotificationsEnabled()) {
            runCatching { manager.notify(id, notification) }
        }
    }

    private fun serviceLine(report: IntegrityReport, location: AlertLocation, feed: FeedState, nowWallMs: Long): String {
        val place = if (location.position == null) "місце невідоме" else "місце: ${Texts.source(location.source)}"
        val link = if (feed.isFresh(nowWallMs)) "" else " · немає зв'язку з сервером"
        return "${Texts.state(report.state)} · $place$link"
    }

    private fun openApp(pick: Boolean): PendingIntent = PendingIntent.getActivity(
        context, if (pick) 21 else 20,
        Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(MainActivity.EXTRA_PICK_LOCATION, pick),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    private fun serviceAction(action: String, requestCode: Int): PendingIntent = PendingIntent.getService(
        context, requestCode, Intent(context, GuardService::class.java).setAction(action),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )
}
