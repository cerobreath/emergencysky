package ua.emergencysky.alerts.ui

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.SystemClock
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.util.Locale
import kotlinx.coroutines.delay
import ua.emergencysky.alerts.app.AppGraph
import ua.emergencysky.alerts.app.GuardStatus
import ua.emergencysky.alerts.feed.FeedState
import ua.emergencysky.alerts.integrity.BandStatus
import ua.emergencysky.alerts.integrity.IntegrityReport
import ua.emergencysky.alerts.location.AlertLocation
import ua.emergencysky.alerts.location.LocationNotice
import ua.emergencysky.alerts.location.PinnedPoint
import ua.emergencysky.alerts.service.GuardService
import ua.emergencysky.alerts.zones.Sensitivity
import ua.emergencysky.alerts.zones.ZoneRisk

private fun Context.hasFineLocation() =
    ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED

private val requiredPermissions = buildList {
    add(Manifest.permission.ACCESS_FINE_LOCATION)
    add(Manifest.permission.ACCESS_COARSE_LOCATION)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) add(Manifest.permission.POST_NOTIFICATIONS)
}.toTypedArray()

@Composable
fun HomeScreen(onPickLocation: () -> Unit) {
    val context = LocalContext.current
    val settings = AppGraph.settings
    val running by GuardStatus.running.collectAsStateWithLifecycle()
    val report by GuardStatus.integrity.collectAsStateWithLifecycle()
    val location by GuardStatus.location.collectAsStateWithLifecycle()
    val feed by GuardStatus.feed.collectAsStateWithLifecycle()
    val risks by GuardStatus.risks.collectAsStateWithLifecycle()
    val manual by settings.manualPoint.collectAsStateWithLifecycle()
    val lastTrusted by settings.lastTrustedPoint.collectAsStateWithLifecycle()
    val sensitivity by settings.sensitivity.collectAsStateWithLifecycle()
    val feedUrl by settings.feedUrl.collectAsStateWithLifecycle()
    val osnmaEnabled by settings.osnmaEnabled.collectAsStateWithLifecycle()
    val osnmaPipeline by GuardStatus.osnma.collectAsStateWithLifecycle()
    val now by produceState(System.currentTimeMillis()) {
        while (true) {
            delay(1_000)
            value = System.currentTimeMillis()
        }
    }
    val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (context.hasFineLocation()) GuardService.start(context)
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).safeDrawingPadding(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item { Header() }
        item {
            ProtectionCard(running) { enable ->
                if (enable) permissionLauncher.launch(requiredPermissions) else GuardService.stop(context)
            }
        }
        if (running && location.notice != LocationNotice.NONE) {
            item { NoticeCard(location, report, lastTrusted, onPickLocation) { pinned -> settings.pinManualPoint(pinned.position) } }
        }
        if (running) item { ThreatsCard(risks, location, feed, now) }
        if (running) item { IntegrityCard(report, Texts.osnma(osnmaPipeline, report.osnma, SystemClock.elapsedRealtime())) }
        item { LocationCard(running, location, manual, lastTrusted, now, onPickLocation) { settings.clearManualPoint() } }
        item { SettingsCard(feedUrl, sensitivity, osnmaEnabled, settings::setFeedUrl, settings::setSensitivity, settings::setOsnmaEnabled) }
    }
}

@Composable
private fun Header() {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(14.dp).background(Brand.Red, RoundedCornerShape(2.dp)))
        Spacer(Modifier.width(10.dp))
        Column {
            Text(Texts.APP, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold)
            Text("Тривоги для твого місця без Telegram", style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun Panel(accent: Color? = null, content: @Composable () -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        shape = RoundedCornerShape(10.dp),
    ) {
        Row(Modifier.height(IntrinsicSize.Min)) {
            if (accent != null) Box(Modifier.width(4.dp).fillMaxHeight().background(accent))
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) { content() }
        }
    }
}

@Composable
private fun Caption(text: String) {
    Text(text.uppercase(Locale.ROOT), style = MaterialTheme.typography.labelMedium,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun ProtectionCard(running: Boolean, onToggle: (Boolean) -> Unit) {
    Panel {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(if (running) "Захист увімкнено" else "Захист вимкнено", style = MaterialTheme.typography.titleMedium)
                Text(
                    if (running) "Стежимо за GNSS і зонами загроз у фоні" else "Увімкни, щоб отримувати тривоги",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Switch(checked = running, onCheckedChange = onToggle)
        }
    }
}

@Composable
private fun NoticeCard(
    location: AlertLocation,
    report: IntegrityReport,
    lastTrusted: PinnedPoint?,
    onPickLocation: () -> Unit,
    onConfirm: (PinnedPoint) -> Unit,
) {
    val color = if (location.alarmsAllowed) Brand.Amber else Brand.Red
    Panel(accent = color) {
        Text(Texts.noticeTitle(location.notice, report.state), style = MaterialTheme.typography.titleMedium, color = color)
        Text(Texts.noticeBody(location.notice), style = MaterialTheme.typography.bodyMedium)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onPickLocation) { Text("Обрати на мапі") }
            if (lastTrusted != null && location.notice == LocationNotice.INTERFERENCE_PICK) {
                OutlinedButton(onClick = { onConfirm(lastTrusted) }) { Text("Я там же") }
            }
        }
    }
}

@Composable
private fun ThreatsCard(risks: List<ZoneRisk>, location: AlertLocation, feed: FeedState, now: Long) {
    val inside = risks.filter { it.inside }.sortedBy { it.eta?.lower ?: Double.MAX_VALUE }
    Panel(accent = if (inside.any { it.alarm }) Brand.Red else null) {
        Caption("Загрози")
        when {
            !feed.isFresh(now) -> Text("Немає зв'язку з сервером тривог" + (feed.lastError?.let { ": $it" } ?: ""),
                color = Brand.Amber)
            location.position == null -> Text("Місце невідоме, тому зони не перевіряємо")
            inside.isEmpty() -> Text("Твоє місце поза зонами загроз. Цілей у стрічці: ${risks.size}")
            else -> inside.forEach { risk ->
                Text(Texts.alarmTitle(risk.zone.threat, risk.eta), fontWeight = FontWeight.SemiBold,
                    color = if (risk.alarm) Brand.Red else MaterialTheme.colorScheme.onSurface)
            }
        }
    }
}

@Composable
private fun IntegrityCard(report: IntegrityReport, osnmaLine: String?) {
    val color = stateColor(report.state)
    Panel(accent = color) {
        Caption("Сигнал GNSS")
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(10.dp).background(color, CircleShape))
            Spacer(Modifier.width(8.dp))
            Text(Texts.state(report.state), style = MaterialTheme.typography.titleMedium, color = color)
        }
        report.indicators.sortedBy { it.kind }.forEach { Text("• " + Texts.indicator(it), style = MaterialTheme.typography.bodyMedium) }
        if (report.agcMissing) {
            Text("Телефон не віддає AGC: глушіння бачимо лише за втратою сигналу",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        osnmaLine?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
        report.bands.filter { it.signals > 0 || it.recentAgcDb != null }.forEach { BandRow(it) }
    }
}

@Composable
private fun BandRow(band: BandStatus) {
    fun db(value: Double?) = value?.let { String.format(Locale.ROOT, "%5.1f", it) } ?: "    –"
    Text(
        "${band.key.label.padEnd(9)} супутн. ${band.signals.toString().padStart(2)}  C/N0 ${db(band.recentCn0DbHz.takeIf { band.signals > 0 })}  AGC ${db(band.recentAgcDb)}",
        fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
}

@Composable
private fun LocationCard(
    running: Boolean,
    location: AlertLocation,
    manual: PinnedPoint?,
    lastTrusted: PinnedPoint?,
    now: Long,
    onPickLocation: () -> Unit,
    onForgetManual: () -> Unit,
) {
    Panel {
        Caption("Місце для тривог")
        if (running) {
            val position = location.position
            Text(if (position == null) "Невідоме" else Texts.coordinates(position), style = MaterialTheme.typography.titleMedium)
            Text("Джерело: ${Texts.source(location.source)} ${Texts.accuracy(location.accuracyM)} ${Texts.age(location.wallMs, now)}"
                .replace(Regex(" +"), " ").trim(),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        manual?.let {
            Text("Обране вручну: ${Texts.coordinates(it.position)}, ${Texts.age(it.wallMs, now)}", style = MaterialTheme.typography.bodySmall)
        }
        lastTrusted?.let {
            Text("Остання перевірена GNSS: ${Texts.coordinates(it.position)}, ${Texts.age(it.wallMs, now)}",
                style = MaterialTheme.typography.bodySmall)
        }
        Text("Коли GNSS заглушено або підмінено, тривоги йдуть за обраним вручну місцем, а без нього — за Wi-Fi і вишками зв'язку.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onPickLocation) { Text(if (manual == null) "Обрати місце" else "Змінити місце") }
            if (manual != null) OutlinedButton(onClick = onForgetManual) { Text("Забути") }
        }
    }
}

@Composable
private fun SettingsCard(
    feedUrl: String,
    sensitivity: Sensitivity,
    osnmaEnabled: Boolean,
    onFeedUrl: (String) -> Unit,
    onSensitivity: (Sensitivity) -> Unit,
    onOsnma: (Boolean) -> Unit,
) {
    var draft by remember(feedUrl) { mutableStateOf(feedUrl) }
    Panel {
        Caption("Налаштування")
        OutlinedTextField(
            value = draft,
            onValueChange = { draft = it },
            label = { Text("Сервер тривог") },
            placeholder = { Text("https://…") },
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            modifier = Modifier.fillMaxWidth(),
        )
        if (draft.trim() != feedUrl) Button(onClick = { onFeedUrl(draft) }) { Text("Зберегти адресу") }
        Text("Тривога, коли ціль долетить за:", style = MaterialTheme.typography.bodyMedium)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Sensitivity.entries.forEach { option ->
                FilterChip(selected = option == sensitivity, onClick = { onSensitivity(option) },
                    label = { Text(Texts.sensitivity(option)) })
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Перевірка Galileo OSNMA", style = MaterialTheme.typography.bodyMedium)
                Text("Безперервне відстеження супутників і криптоперевірка навігаційних даних. Більше витрачає батарею.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(checked = osnmaEnabled, onCheckedChange = onOsnma)
        }
    }
}
