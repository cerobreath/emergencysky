package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.random.Random

class GalileoInavPageTest {

    @Test
    fun splitsAndroidPackingLikeUpstreamSlicesTheNominalPage() {
        val random = Random(42)
        repeat(50) {
            val nominal = random.nextBytes(30)
            nominal.setBitAt(0, false)
            nominal.setBitAt(120, true)
            val page = splitAndroidGalileoInav(androidPackingOfNominalPage(nominal))!!
            val expectedWord = BitString.of(nominal, 2, 112) + BitString.of(nominal, 122, 16)
            val expectedOsnma = BitString.of(nominal, 138, 40)
            assertArrayEquals(expectedWord.toByteArray(), page.word)
            assertArrayEquals(expectedOsnma.toByteArray(), page.osnma)
            assertTrue(page.evenOddValid)
            assertEquals(INAV_WORD_BYTES, page.word.size)
            assertEquals(OSNMA_DATA_MESSAGE_BYTES, page.osnma.size)
        }
    }

    @Test
    fun swappedPagePartsAreFlagged() {
        val nominal = ByteArray(30)
        nominal.setBitAt(0, true)
        nominal.setBitAt(120, false)
        assertFalse(splitAndroidGalileoInav(androidPackingOfNominalPage(nominal))!!.evenOddValid)
    }

    @Test
    fun shortBuffersAreRejected() {
        assertNull(splitAndroidGalileoInav(ByteArray(28)))
    }

    @Test
    fun pagesCompareByContent() {
        assertEquals(
            GalileoInavPage(ByteArray(16) { 1 }, ByteArray(5) { 2 }, true),
            GalileoInavPage(ByteArray(16) { 1 }, ByteArray(5) { 2 }, true),
        )
    }
}

internal fun androidPackingOfNominalPage(nominalPage240: ByteArray): ByteArray {
    require(nominalPage240.size == 30)
    val packed = BitString.of(nominalPage240, 0, AndroidInavLayout.PAGE_PART_BITS) +
        BitString.of(nominalPage240, 120, AndroidInavLayout.PAGE_PART_BITS)
    return packed.toByteArray()
}
