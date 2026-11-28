package ua.emergencysky.alerts.osnma

internal enum class EventLevel(val label: String) { INFO("info"), WARN("warn"), ERROR("error") }

internal class OsnmaRecorder(private val capacity: Int = DEFAULT_CAPACITY) {
    private val recentEvents = ArrayDeque<String>()

    var latestNmaStatus: NmaStatus? = null
    var krootVerified = false
    var krootsVerified = 0
    var krootFailed = 0
    var teslaKeysVerified = 0
    var teslaKeysFailed = 0
    var staleTeslaKeys = 0
    var tagsVerified = 0
    var tagsFailed = 0
    var dummyTagsVerified = 0
    var dummyTagsFailed = 0
    var macseqFailed = 0
    var adkdFailed = 0
    var publicKeysVerified = 0
    var merkleProofsFailed = 0
    var alertMessages = 0
    var dsmBlockMismatches = 0
    var otherErrors = 0
    private val failedTagsByPrnd = mutableMapOf<Int, Int>()

    val tagsFailedBySvn: Map<Int, Int> get() = failedTagsByPrnd.toMap()

    val events: List<String> get() = recentEvents.toList()

    fun tagChecked(verified: Boolean, dummy: Boolean, prnd: Int) {
        if (verified) {
            tagsVerified += 1
            if (dummy) dummyTagsVerified += 1
        } else {
            tagsFailed += 1
            if (dummy) dummyTagsFailed += 1
            failedTagsByPrnd[prnd] = (failedTagsByPrnd[prnd] ?: 0) + 1
        }
    }

    fun info(message: String) = record(EventLevel.INFO, message)

    fun warn(message: String) = record(EventLevel.WARN, message)

    fun error(message: String) = record(EventLevel.ERROR, message)

    fun otherError(message: String) {
        otherErrors += 1
        error(message)
    }

    private fun record(level: EventLevel, message: String) {
        if (recentEvents.size == capacity) recentEvents.removeFirst()
        recentEvents.addLast("${level.label}: $message")
    }

    companion object {
        const val DEFAULT_CAPACITY = 50
    }
}
