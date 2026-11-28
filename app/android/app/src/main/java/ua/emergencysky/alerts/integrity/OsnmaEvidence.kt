package ua.emergencysky.alerts.integrity

data class OsnmaObservation(
    val elapsedMs: Long,
    val tagsVerified: Int,
    val tagsFailed: Int,
    val authenticatedSvns: Set<Int>,
    val nmaStatus: String?,
)

data class OsnmaSummary(
    val authenticatedSvns: Set<Int>,
    val lastVerifiedElapsedMs: Long?,
    val tagsVerified: Int,
    val tagsFailed: Int,
    val coveragePercent: Int,
    val nmaStatus: String?,
)

data class OsnmaThresholds(
    val subframeMs: Long = 30_000,
    val coverageWindowSubframes: Int = 60,
    val failureWindowMs: Long = 600_000,
    val minFailures: Int = 2,
)

class OsnmaEvidence(private val t: OsnmaThresholds = OsnmaThresholds()) {
    private data class Change(val elapsedMs: Long, val verified: Int, val failed: Int)

    private val changes = ArrayDeque<Change>()
    private val verifiedSubframes = sortedSetOf<Long>()
    private var firstSubframe: Long? = null
    private var latest: OsnmaObservation? = null
    private var lastVerifiedElapsedMs: Long? = null

    fun observe(observation: OsnmaObservation) {
        val previous = latest
        val verified = observation.tagsVerified - (previous?.tagsVerified ?: 0)
        val failed = observation.tagsFailed - (previous?.tagsFailed ?: 0)
        latest = observation
        val subframe = observation.elapsedMs / t.subframeMs
        if (firstSubframe == null) firstSubframe = subframe
        if (verified > 0 || failed > 0) changes.addLast(Change(observation.elapsedMs, verified.coerceAtLeast(0), failed.coerceAtLeast(0)))
        if (verified > 0) {
            verifiedSubframes += subframe
            lastVerifiedElapsedMs = observation.elapsedMs
        }
        forget(observation.elapsedMs)
    }

    fun tagFailuresDominate(nowElapsedMs: Long): Boolean {
        forget(nowElapsedMs)
        val everVerified = (latest?.tagsVerified ?: 0) > 0
        val failed = changes.sumOf { it.failed }
        val verified = changes.sumOf { it.verified }
        return everVerified && failed >= t.minFailures && failed > verified
    }

    fun summary(nowElapsedMs: Long): OsnmaSummary? {
        val observation = latest ?: return null
        forget(nowElapsedMs)
        val current = nowElapsedMs / t.subframeMs
        val start = maxOf(firstSubframe ?: current, current - t.coverageWindowSubframes + 1)
        val span = (current - start + 1).coerceAtLeast(1)
        val covered = verifiedSubframes.count { it in start..current }
        return OsnmaSummary(
            authenticatedSvns = observation.authenticatedSvns,
            lastVerifiedElapsedMs = lastVerifiedElapsedMs,
            tagsVerified = observation.tagsVerified,
            tagsFailed = observation.tagsFailed,
            coveragePercent = (covered * 100 / span).toInt(),
            nmaStatus = observation.nmaStatus,
        )
    }

    private fun forget(nowElapsedMs: Long) {
        while (changes.isNotEmpty() && nowElapsedMs - changes.first().elapsedMs > t.failureWindowMs) changes.removeFirst()
        val oldest = nowElapsedMs / t.subframeMs - t.coverageWindowSubframes + 1
        verifiedSubframes.headSet(oldest).clear()
    }
}
