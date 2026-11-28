package ua.emergencysky.alerts.zones

enum class ClearReason { TRACK_ENDED, LEFT_ZONE }

sealed interface AlarmAction {
    val warningId: String

    data class Raise(val risk: ZoneRisk) : AlarmAction {
        override val warningId get() = risk.zone.warningId
    }

    data class Revise(val risk: ZoneRisk) : AlarmAction {
        override val warningId get() = risk.zone.warningId
    }

    data class Clear(override val warningId: String, val reason: ClearReason) : AlarmAction
}

class AlarmBook(private val endedCapacity: Int = 512) {
    private val raised = mutableMapOf<String, String>()
    private val ended = LinkedHashSet<String>()

    val raisedIds: Set<String> get() = raised.keys.toSet()

    fun reconcile(risks: List<ZoneRisk>): List<AlarmAction> {
        val present = risks.associateBy { it.zone.warningId }
        val actions = mutableListOf<AlarmAction>()
        for (id in raised.keys.filter { it !in present }) {
            end(id)
            actions += AlarmAction.Clear(id, ClearReason.TRACK_ENDED)
        }
        for (risk in risks) {
            val id = risk.zone.warningId
            if (id in ended) continue
            val revision = raised[id]
            when {
                revision == null && risk.alarm -> {
                    raised[id] = risk.zone.updatedUtc
                    actions += AlarmAction.Raise(risk)
                }
                revision == null -> Unit
                !risk.inside -> {
                    end(id)
                    actions += AlarmAction.Clear(id, ClearReason.LEFT_ZONE)
                }
                risk.alarm && revision != risk.zone.updatedUtc -> {
                    raised[id] = risk.zone.updatedUtc
                    actions += AlarmAction.Revise(risk)
                }
            }
        }
        return actions
    }

    private fun end(id: String) {
        raised.remove(id)
        ended += id
        while (ended.size > endedCapacity) ended.remove(ended.first())
    }
}
