package ua.emergencysky.alerts.ui

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.text.Collator
import java.util.Locale
import org.maplibre.android.camera.CameraPosition
import org.maplibre.android.geometry.LatLng
import org.maplibre.android.maps.MapView
import org.maplibre.android.maps.Style
import ua.emergencysky.alerts.app.AppGraph
import ua.emergencysky.alerts.geo.LatLon

private val CHERNIHIV = LatLon(51.4941, 31.29433)

private const val OSM_STYLE = """{
  "version": 8,
  "sources": {
    "osm": {
      "type": "raster",
      "tiles": ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      "tileSize": 256,
      "maxzoom": 19,
      "attribution": "© OpenStreetMap contributors"
    }
  },
  "layers": [{"id": "osm", "type": "raster", "source": "osm"}]
}"""

data class Hromada(val name: String, val position: LatLon)

private fun loadHromadas(context: Context): List<Hromada> {
    val collator = Collator.getInstance(Locale.forLanguageTag("uk"))
    return context.assets.open("hromadas_chernihiv.csv").bufferedReader(Charsets.UTF_8).useLines { lines ->
        lines.drop(1).mapNotNull { line ->
            val parts = line.split(",")
            val latitude = parts.getOrNull(2)?.toDoubleOrNull()
            val longitude = parts.getOrNull(3)?.toDoubleOrNull()
            if (parts.size != 4 || latitude == null || longitude == null) null else Hromada(parts[0], LatLon(latitude, longitude))
        }.sortedWith(compareBy(collator) { it.name }).toList()
    }
}

private fun wrapLongitude(longitude: Double) = ((longitude + 540.0) % 360.0) - 180.0

@Composable
fun PickLocationScreen(onDone: () -> Unit) {
    val settings = AppGraph.settings
    val manual by settings.manualPoint.collectAsStateWithLifecycle()
    val trusted by settings.lastTrustedPoint.collectAsStateWithLifecycle()
    val lastTrusted = trusted
    val start = remember { manual?.position ?: lastTrusted?.position ?: CHERNIHIV }
    var center by remember { mutableStateOf(start) }
    var listMode by remember { mutableStateOf(false) }
    val choose: (LatLon) -> Unit = { position ->
        settings.pinManualPoint(position)
        onDone()
    }

    Column(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).safeDrawingPadding()) {
        Column(Modifier.padding(16.dp)) {
            Text("Де ти приблизно?", style = MaterialTheme.typography.titleLarge)
            Text(
                if (listMode) "Обери громаду: візьмемо її центр." else "Посунь мапу так, щоб хрестик був на твоєму місці.",
                style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Box(Modifier.weight(1f).fillMaxWidth()) {
            if (listMode) {
                HromadaList { choose(it.position) }
            } else {
                MapPicker(start) { center = it }
                Crosshair(Modifier.align(Alignment.Center))
            }
        }
        Column(Modifier.padding(16.dp)) {
            if (!listMode) Text(Texts.coordinates(center), style = MaterialTheme.typography.bodyMedium)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                if (!listMode) Button(onClick = { choose(center) }) { Text("Я тут") }
                OutlinedButton(onClick = { listMode = !listMode }) { Text(if (listMode) "Мапа" else "Список громад") }
                TextButton(onClick = onDone) { Text("Скасувати") }
            }
            if (lastTrusted != null) {
                TextButton(onClick = { choose(lastTrusted.position) }) { Text("Взяти останню перевірену позицію GNSS") }
            }
        }
    }
}

@Composable
private fun Crosshair(modifier: Modifier) {
    Box(
        modifier.size(36.dp).drawBehind {
            val stroke = 3.dp.toPx()
            val gap = 5.dp.toPx()
            val middle = Offset(size.width / 2, size.height / 2)
            drawLine(Brand.Red, Offset(0f, middle.y), Offset(middle.x - gap, middle.y), stroke)
            drawLine(Brand.Red, Offset(middle.x + gap, middle.y), Offset(size.width, middle.y), stroke)
            drawLine(Brand.Red, Offset(middle.x, 0f), Offset(middle.x, middle.y - gap), stroke)
            drawLine(Brand.Red, Offset(middle.x, middle.y + gap), Offset(middle.x, size.height), stroke)
        },
    )
}

@Composable
private fun HromadaList(onSelect: (Hromada) -> Unit) {
    val context = LocalContext.current
    val hromadas = remember { loadHromadas(context) }
    LazyColumn(Modifier.fillMaxSize()) {
        items(hromadas) { hromada ->
            Text(hromada.name, modifier = Modifier.fillMaxWidth().clickable { onSelect(hromada) }.padding(16.dp),
                style = MaterialTheme.typography.bodyLarge)
            HorizontalDivider(color = MaterialTheme.colorScheme.surfaceVariant)
        }
    }
}

@Composable
private fun MapPicker(start: LatLon, onCenterChanged: (LatLon) -> Unit) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val latestOnCenterChanged by rememberUpdatedState(onCenterChanged)
    val mapView = remember {
        MapView(context).also { view ->
            view.getMapAsync { map ->
                map.setStyle(Style.Builder().fromJson(OSM_STYLE))
                map.cameraPosition = CameraPosition.Builder().target(LatLng(start.latitude, start.longitude)).zoom(11.0).build()
                map.uiSettings.isRotateGesturesEnabled = false
                map.uiSettings.isTiltGesturesEnabled = false
                map.addOnCameraIdleListener {
                    map.cameraPosition.target?.let { latestOnCenterChanged(LatLon(it.latitude, wrapLongitude(it.longitude))) }
                }
            }
        }
    }
    DisposableEffect(lifecycle, mapView) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_CREATE -> mapView.onCreate(null)
                Lifecycle.Event.ON_START -> mapView.onStart()
                Lifecycle.Event.ON_RESUME -> mapView.onResume()
                Lifecycle.Event.ON_PAUSE -> mapView.onPause()
                Lifecycle.Event.ON_STOP -> mapView.onStop()
                Lifecycle.Event.ON_DESTROY -> mapView.onDestroy()
                else -> Unit
            }
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            val state = lifecycle.currentState
            if (state.isAtLeast(Lifecycle.State.RESUMED)) mapView.onPause()
            if (state.isAtLeast(Lifecycle.State.STARTED)) mapView.onStop()
            if (state != Lifecycle.State.DESTROYED) mapView.onDestroy()
        }
    }
    AndroidView(factory = { mapView }, modifier = Modifier.fillMaxSize())
}
