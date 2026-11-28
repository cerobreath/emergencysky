package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CollectorsTest {

    @Test
    fun collectDsmFromHkrootsBroadcastOn20220307() {
        val hkroots = listOf(
            "52 25 01 9d 5b 6e 1d d1 87 b9 45 3c df 06 ca",
            "52 23 a4 c6 6d 7e 3d 29 18 53 ba 5a 13 c9 c3",
            "52 27 cb 12 29 89 77 35 c0 21 b0 41 73 93 b5",
            "52 26 7f 34 ea 14 97 52 5a af 18 f1 f9 f1 fc",
            "52 24 48 4a 26 77 70 11 2a 13 38 3e a5 2d 3a",
            "52 20 22 50 49 21 04 98 21 25 d3 96 4d a3 a2",
            "52 27 cb 12 29 89 77 35 c0 21 b0 41 73 93 b5",
            "52 25 01 9d 5b 6e 1d d1 87 b9 45 3c df 06 ca",
            "52 20 22 50 49 21 04 98 21 25 d3 96 4d a3 a2",
            "52 20 22 50 49 21 04 98 21 25 d3 96 4d a3 a2",
            "52 26 7f 34 ea 14 97 52 5a af 18 f1 f9 f1 fc",
            "52 21 84 1e 1d e4 d4 58 c0 e9 84 24 76 e0 04",
            "52 27 cb 12 29 89 77 35 c0 21 b0 41 73 93 b5",
            "52 22 66 6c f3 79 58 de 28 51 97 a2 63 53 f1",
        ).map { hex(it) }
        val collect = CollectDsm()
        hkroots.forEachIndexed { index, hkroot ->
            val result = collect.feed(DsmHeader(hkroot.unsignedAt(1)), hkroot.copyOfRange(2, hkroot.size))
            if (index != hkroots.lastIndex) {
                assertNull(result)
                assertFalse(collect.done)
            } else {
                assertNotNull(result)
                assertEquals(2, result!!.id)
                assertEquals(DsmType.KROOT, result.dsmType)
                assertArrayEquals(hex(BitfieldsTest.DSM_KROOT_2022_03_07), result.data)
                assertTrue(collect.done)
            }
        }
    }

    @Test
    fun collectSubframeStartingMidSubframe() {
        val satellite = svn(1)
        val wn = 1234
        val collector = CollectSubframe()
        val delta = 5
        val tow0 = 123 * Gst.SECONDS_PER_SUBFRAME + delta
        val tow1 = tow0 + Gst.SECONDS_PER_SUBFRAME - delta
        var counter = 0
        for (tow in tow0 until tow1 step 2) {
            val data = ByteArray(OSNMA_DATA_MESSAGE_BYTES) { counter.toByte() }.also { it[0] = (it[0].toInt() xor 0xFF).toByte() }
            assertNull(collector.feed(data, satellite, Gst(wn, tow)))
            counter += 1
        }
        val counter0 = counter
        val tow2 = tow1 + Gst.SECONDS_PER_SUBFRAME
        for (tow in tow1 until tow2 step 2) {
            val data = ByteArray(OSNMA_DATA_MESSAGE_BYTES) { counter.toByte() }.also { it[0] = (it[0].toInt() xor 0xFF).toByte() }
            val result = collector.feed(data, satellite, Gst(wn, tow))
            counter += 1
            if (tow != tow2 - 2) {
                assertNull(result)
            } else {
                val expectedHkroot = ByteArray(HKROOT_MESSAGE_BYTES) { ((counter0 + it) xor 0xFF).toByte() }
                val expectedMack = ByteArray(MACK_MESSAGE_BYTES) { (counter0 + it / MACK_SECTION_BYTES).toByte() }
                assertNotNull(result)
                assertArrayEquals(expectedHkroot, result!!.hkroot)
                assertArrayEquals(expectedMack, result.mack)
                assertEquals(Gst(wn, tow1), result.gst)
            }
        }
    }

    @Test
    fun mackStorageKeepsTwelveSubframesOfHistory() {
        val storage = MackStorage()
        val message = ByteArray(MACK_MESSAGE_BYTES) { it.toByte() }
        val first = Gst(1268, 208890)
        assertTrue(storage.store(message, svn(3), first, NmaStatus.OPERATIONAL))
        for (subframe in 1 until StorageSize.FULL.mackDepth) {
            storage.store(message, svn(4), first.addSubframes(subframe), NmaStatus.OPERATIONAL)
        }
        assertArrayEquals(message, storage.get(svn(3), first)!!.message)
        assertNull(storage.get(svn(4), first))
        storage.store(message, svn(4), first.addSubframes(StorageSize.FULL.mackDepth), NmaStatus.OPERATIONAL)
        assertNull(storage.get(svn(3), first))
    }

    @Test
    fun cedWordsAreAssembledIntoTheAdkd0MessageInWordTypeOrder() {
        val words = (1..5).map { type ->
            ByteArray(INAV_WORD_BYTES) { (type * 37 + it * 11).toByte() }.also { it[0] = ((type shl 2) or 1).toByte() }
        }
        val slot = CedAndStatus()
        words.reversed().forEach { slot.feed(it, svn(7)) }
        val expected = BitString.of(words[0], 6, 120) + BitString.of(words[1], 6, 120) +
            BitString.of(words[2], 6, 122) + BitString.of(words[3], 6, 120) + BitString.of(words[4], 6, 67)
        assertEquals(expected, slot.messageBits())
        assertEquals(0, slot.maxAge())
    }

    @Test
    fun timingWordsAreTakenOnlyFromE1b() {
        val word6 = ByteArray(INAV_WORD_BYTES) { (it * 13 + 1).toByte() }.also { it[0] = (6 shl 2).toByte() }
        val word10 = ByteArray(INAV_WORD_BYTES) { (it * 7 + 3).toByte() }.also { it[0] = (10 shl 2).toByte() }
        val e5b = TimingParameters()
        e5b.feed(word6, svn(7), InavBand.E5B)
        assertEquals(255, e5b.minAge())
        val e1b = TimingParameters()
        e1b.feed(word6, svn(7), InavBand.E1B)
        e1b.feed(word10, svn(7), InavBand.E1B)
        assertEquals(BitString.of(word6, 6, 99) + BitString.of(word10, 86, 42), e1b.messageBits())
    }
}
