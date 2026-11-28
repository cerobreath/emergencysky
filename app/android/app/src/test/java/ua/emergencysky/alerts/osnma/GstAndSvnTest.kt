package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class GstAndSvnTest {

    @Test
    fun addSeconds() {
        val gst = Gst(1177, 175767)
        val nextPage = gst.addSeconds(2)
        assertEquals(Gst(1177, 175769), nextPage)
        assertEquals(gst, nextPage.addSeconds(-2))
    }

    @Test
    fun addSecondsAcrossWeekBoundary() {
        assertEquals(Gst(1178, 1), Gst(1177, 604_799).addSeconds(2))
        assertEquals(Gst(1176, 604_799), Gst(1177, 0).addSeconds(-1))
    }

    @Test
    fun addSubframes() {
        val gst = Gst(1177, 175767)
        val later = gst.addSubframes(3)
        assertEquals(Gst(1177, 175857), later)
        assertEquals(gst, later.addSubframes(-3))
    }

    @Test
    fun subframeStart() {
        val gst = Gst(1177, 175767)
        assertEquals(Gst(1177, 175740), gst.subframeStart())
        assertFalse(gst.isSubframeStart)
        assertTrue(gst.subframeStart().isSubframeStart)
    }

    @Test
    fun subframesDifference() {
        assertEquals(11, Gst(1268, 208920).subframesDifference(Gst(1268, 208590)))
        assertEquals(20160, Gst(1269, 0).subframesDifference(Gst(1268, 0)))
    }

    @Test
    fun ordering() {
        assertTrue(Gst(1268, 5) > Gst(1267, 604_000))
        assertTrue(Gst(1268, 5) < Gst(1268, 6))
    }

    @Test(expected = IllegalArgumentException::class)
    fun towMustBeInsideTheWeek() {
        Gst(1177, 604_800)
    }

    @Test
    fun svnFromInt() {
        for (number in 1..NUM_SVNS) assertNotNull(Svn.of(number))
        assertNull(Svn.of(0))
        assertNull(Svn.of(37))
    }

    @Test
    fun svnFormat() {
        assertEquals("E03", svn(3).toString())
        assertEquals("E24", svn(24).toString())
    }

    @Test
    fun svnIterator() {
        assertEquals((1..36).toList(), Svn.all.map { it.number })
    }
}
