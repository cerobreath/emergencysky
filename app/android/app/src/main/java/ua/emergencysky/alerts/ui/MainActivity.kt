package ua.emergencysky.alerts.ui

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

class MainActivity : ComponentActivity() {
    private val pickRequests = MutableStateFlow(0)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        consume(intent)
        setContent {
            EmergencySkyTheme {
                Surface(color = MaterialTheme.colorScheme.background) {
                    AppRoot(pickRequests)
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        consume(intent)
    }

    private fun consume(intent: Intent?) {
        if (intent?.getBooleanExtra(EXTRA_PICK_LOCATION, false) != true) return
        intent.removeExtra(EXTRA_PICK_LOCATION)
        pickRequests.value += 1
    }

    companion object {
        const val EXTRA_PICK_LOCATION = "ua.emergencysky.alerts.extra.PICK_LOCATION"
    }
}

@Composable
private fun AppRoot(pickRequests: StateFlow<Int>) {
    var picking by rememberSaveable { mutableStateOf(false) }
    val requests by pickRequests.collectAsStateWithLifecycle()
    LaunchedEffect(requests) {
        if (requests > 0) picking = true
    }
    BackHandler(enabled = picking) { picking = false }
    if (picking) {
        PickLocationScreen(onDone = { picking = false })
    } else {
        HomeScreen(onPickLocation = { picking = true })
    }
}
