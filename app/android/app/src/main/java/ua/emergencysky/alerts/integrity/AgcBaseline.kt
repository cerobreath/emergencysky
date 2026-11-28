package ua.emergencysky.alerts.integrity

import kotlin.math.max

class AgcBaseline(initial: Map<BandKey, Stat> = emptyMap()) {
    data class Stat(val meanDb: Double, val samples: Int)

    private val stats = initial.toMutableMap()

    val snapshot: Map<BandKey, Stat> get() = stats.toMap()

    fun usable(key: BandKey, minSamples: Int): Double? = stats[key]?.takeIf { it.samples >= minSamples }?.meanDb

    fun learn(key: BandKey, levelDb: Double, alpha: Double) {
        if (!levelDb.isFinite()) return
        val current = stats[key]
        stats[key] = if (current == null) {
            Stat(levelDb, 1)
        } else {
            val samples = if (current.samples == Int.MAX_VALUE) current.samples else current.samples + 1
            val weight = max(alpha, 1.0 / samples)
            Stat(current.meanDb + weight * (levelDb - current.meanDb), samples)
        }
    }

    fun encode(): String = stats.entries.joinToString(";") { (key, stat) ->
        "${key.constellation.code}:${key.band.name}=${stat.meanDb}:${stat.samples}"
    }

    companion object {
        fun decode(text: String?): AgcBaseline {
            if (text.isNullOrBlank()) return AgcBaseline()
            val entries = text.split(";").mapNotNull { entry ->
                val (keyPart, statPart) = entry.split("=").takeIf { it.size == 2 } ?: return@mapNotNull null
                val (code, bandName) = keyPart.split(":").takeIf { it.size == 2 } ?: return@mapNotNull null
                val (mean, samples) = statPart.split(":").takeIf { it.size == 2 } ?: return@mapNotNull null
                val band = Band.entries.firstOrNull { it.name == bandName } ?: return@mapNotNull null
                val key = BandKey(Constellation.of(code.toIntOrNull() ?: return@mapNotNull null), band)
                val stat = Stat(mean.toDoubleOrNull()?.takeIf { it.isFinite() } ?: return@mapNotNull null,
                    samples.toIntOrNull()?.takeIf { it > 0 } ?: return@mapNotNull null)
                key to stat
            }
            return AgcBaseline(entries.toMap())
        }
    }
}
