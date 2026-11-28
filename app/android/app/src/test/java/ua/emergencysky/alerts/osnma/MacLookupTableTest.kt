package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertEquals
import org.junit.Test

class MacLookupTableTest {

    @Test
    fun lookups() {
        assertEquals(Checked.Ok(MacLTSlot.Flex), MacLookupTable.entry(34, 0, 1))
        assertEquals(Checked.Ok(MacLTSlot.Fixed(Adkd.INAV_TIMING, AuthObject.SELF_AUTH)), MacLookupTable.entry(34, 0, 2))
        assertEquals(Checked.Ok(MacLTSlot.Fixed(Adkd.SLOW_MAC, AuthObject.CROSS_AUTH)), MacLookupTable.entry(34, 1, 5))
        assertEquals(Checked.Failed(MacLTError.INVALID_MACLT), MacLookupTable.entry(26, 0, 1))
        assertEquals(Checked.Failed(MacLTError.INVALID_TAG_NUMBER), MacLookupTable.entry(34, 0, 6))
    }

    @Test(expected = IllegalArgumentException::class)
    fun lookupWrongMsg() {
        MacLookupTable.entry(34, 2, 1)
    }

    @Test(expected = IllegalArgumentException::class)
    fun lookupWrongTagNumber() {
        MacLookupTable.entry(34, 0, 0)
    }

    @Test
    fun maxFlexEntries() {
        val max = MacLookupTable.entries.maxOf { entry ->
            entry.sequences.maxOf { sequence -> sequence.take(entry.nt - 1).count { it == MacLTSlot.Flex } }
        }
        assertEquals(MacLookupTable.MAX_FLX_ENTRIES, max)
    }

    @Test
    fun flexIndices() {
        assertEquals(listOf(1, 3), MacLookupTable.flexIndices(34, 0).okValue())
        assertEquals(listOf(1), MacLookupTable.flexIndices(34, 1).okValue())
    }
}
