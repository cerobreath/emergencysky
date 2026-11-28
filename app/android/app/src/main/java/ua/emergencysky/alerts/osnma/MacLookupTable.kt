package ua.emergencysky.alerts.osnma

internal enum class AuthObject { SELF_AUTH, CROSS_AUTH }

internal sealed interface MacLTSlot {
    data class Fixed(val adkd: Adkd, val authObject: AuthObject) : MacLTSlot
    data object Flex : MacLTSlot
}

internal enum class MacLTError { INVALID_MACLT, INVALID_TAG_NUMBER }

internal object MacLookupTable {
    const val MAX_FLX_ENTRIES = 4

    private val F00S = MacLTSlot.Fixed(Adkd.INAV_CED, AuthObject.SELF_AUTH)
    private val F00E = MacLTSlot.Fixed(Adkd.INAV_CED, AuthObject.CROSS_AUTH)
    private val F04S = MacLTSlot.Fixed(Adkd.INAV_TIMING, AuthObject.SELF_AUTH)
    private val F12S = MacLTSlot.Fixed(Adkd.SLOW_MAC, AuthObject.SELF_AUTH)
    private val F12E = MacLTSlot.Fixed(Adkd.SLOW_MAC, AuthObject.CROSS_AUTH)
    private val FLX = MacLTSlot.Flex

    class Entry(val id: Int, val nt: Int, val sequences: List<List<MacLTSlot>>)

    val entries: List<Entry> = listOf(
        Entry(27, 6, listOf(
            listOf(F00E, F00E, F00E, F12S, F00E, FLX, FLX, FLX, FLX),
            listOf(F00E, F00E, F04S, F12S, F00E, FLX, FLX, FLX, FLX),
        )),
        Entry(28, 10, listOf(
            listOf(F00E, F00E, F00E, F00S, F00E, F00E, F12S, F00E, F00E),
            listOf(F00E, F00E, F00S, F00E, F00E, F04S, F12S, F00E, F00E),
        )),
        Entry(31, 5, listOf(
            listOf(F00E, F00E, F12S, F00E, FLX, FLX, FLX, FLX, FLX),
            listOf(F00E, F00E, F12S, F04S, FLX, FLX, FLX, FLX, FLX),
        )),
        Entry(33, 6, listOf(
            listOf(F00E, F04S, F00E, F12S, F00E, FLX, FLX, FLX, FLX),
            listOf(F00E, F00E, F12S, F00E, F12E, FLX, FLX, FLX, FLX),
        )),
        Entry(34, 6, listOf(
            listOf(FLX, F04S, FLX, F12S, F00E, FLX, FLX, FLX, FLX),
            listOf(FLX, F00E, F12S, F00E, F12E, FLX, FLX, FLX, FLX),
        )),
        Entry(35, 6, listOf(
            listOf(FLX, F04S, FLX, F12S, FLX, FLX, FLX, FLX, FLX),
            listOf(FLX, FLX, F12S, FLX, FLX, FLX, FLX, FLX, FLX),
        )),
        Entry(36, 5, listOf(
            listOf(FLX, F04S, FLX, F12S, FLX, FLX, FLX, FLX, FLX),
            listOf(FLX, F00E, F12S, F12E, FLX, FLX, FLX, FLX, FLX),
        )),
        Entry(37, 5, listOf(
            listOf(F00E, F04S, F00E, F12S, FLX, FLX, FLX, FLX, FLX),
            listOf(F00E, F00E, F12S, F12E, FLX, FLX, FLX, FLX, FLX),
        )),
        Entry(38, 5, listOf(
            listOf(FLX, F04S, FLX, F12S, FLX, FLX, FLX, FLX, FLX),
            listOf(FLX, FLX, F12S, FLX, FLX, FLX, FLX, FLX, FLX),
        )),
        Entry(39, 4, listOf(
            listOf(FLX, F04S, FLX, FLX, FLX, FLX, FLX, FLX, FLX),
            listOf(FLX, F00E, F12S, FLX, FLX, FLX, FLX, FLX, FLX),
        )),
        Entry(40, 4, listOf(
            listOf(F00E, F04S, F12S, FLX, FLX, FLX, FLX, FLX, FLX),
            listOf(F00E, F00E, F12E, FLX, FLX, FLX, FLX, FLX, FLX),
        )),
        Entry(41, 4, listOf(
            listOf(FLX, F04S, FLX, FLX, FLX, FLX, FLX, FLX, FLX),
            listOf(FLX, FLX, F12S, FLX, FLX, FLX, FLX, FLX, FLX),
        )),
    )

    fun entry(maclt: Int, msg: Int, numTag: Int): Checked<MacLTSlot, MacLTError> {
        require(msg == 0 || msg == 1) { "MAC look-up table message number $msg is not 0 or 1" }
        require(numTag >= 1) { "MAC look-up table tag number must be at least 1" }
        val entry = entries.firstOrNull { it.id == maclt } ?: return Checked.Failed(MacLTError.INVALID_MACLT)
        if (numTag >= entry.nt) return Checked.Failed(MacLTError.INVALID_TAG_NUMBER)
        val slot = entry.sequences[msg][numTag - 1]
        if (slot is MacLTSlot.Fixed) {
            check(slot.adkd != Adkd.INAV_TIMING || slot.authObject == AuthObject.SELF_AUTH)
        }
        return Checked.Ok(slot)
    }

    fun flexIndices(maclt: Int, msg: Int): Checked<List<Int>, MacLTError> {
        require(msg == 0 || msg == 1) { "MAC look-up table message number $msg is not 0 or 1" }
        val entry = entries.firstOrNull { it.id == maclt } ?: return Checked.Failed(MacLTError.INVALID_MACLT)
        val indices = entry.sequences[msg]
            .take(entry.nt - 1)
            .withIndex()
            .filter { it.value == FLX }
            .map { it.index + 1 }
        return Checked.Ok(indices)
    }
}
