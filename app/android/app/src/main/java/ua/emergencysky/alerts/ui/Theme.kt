package ua.emergencysky.alerts.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import ua.emergencysky.alerts.integrity.IntegrityState

object Brand {
    val Ink = Color(0xFF12110D)
    val Surface = Color(0xFF1D1B16)
    val Raised = Color(0xFF29261F)
    val Cream = Color(0xFFE6DCC3)
    val Muted = Color(0xFF9A9384)
    val Red = Color(0xFFE7484C)
    val Amber = Color(0xFFE8A33D)
    val Green = Color(0xFF8DBF7F)
}

fun stateColor(state: IntegrityState): Color = when (state) {
    IntegrityState.OK -> Brand.Green
    IntegrityState.JAMMED -> Brand.Amber
    IntegrityState.SPOOFED -> Brand.Red
    IntegrityState.NO_FIX, IntegrityState.UNKNOWN -> Brand.Muted
}

@Composable
fun EmergencySkyTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Brand.Cream,
            onPrimary = Brand.Ink,
            secondary = Brand.Amber,
            onSecondary = Brand.Ink,
            background = Brand.Ink,
            onBackground = Brand.Cream,
            surface = Brand.Surface,
            onSurface = Brand.Cream,
            surfaceVariant = Brand.Raised,
            onSurfaceVariant = Brand.Muted,
            surfaceContainer = Brand.Surface,
            surfaceContainerHigh = Brand.Raised,
            error = Brand.Red,
            onError = Brand.Ink,
            outline = Brand.Muted,
        ),
        content = content,
    )
}
