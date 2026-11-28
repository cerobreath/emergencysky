package ua.emergencysky.alerts.gnss

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import ua.emergencysky.alerts.osnma.Osnma
import ua.emergencysky.alerts.osnma.OsnmaPublicKey
import ua.emergencysky.alerts.osnma.TestVectorFile
import ua.emergencysky.alerts.osnma.androidPackingOfNominalPage
import ua.emergencysky.alerts.osnma.hexToBytes

private const val FIXTURE = "src/test/java/ua/emergencysky/alerts/osnma/fixtures/16_AUG_2023_GST_05_00_01.csv"
private const val CONFIGURATION_1_ROOT = "0E63F552C8021709043C239032EFFE941BF22C8389032F5F2701E0FBC80148B8"
private const val CONFIGURATION_1_KEY = "0374A925CFA0FF1805E5C5A58FDBA31BF0145D5B5BE2F062D3F8BB2EE98F0F6DB0"
private const val GPS_WEEKS_BEFORE_GST = 1_024L
private const val SECONDS_PER_WEEK = 604_800L
private const val DELIVERY_DELAY_NANOS = 400_000_000L

class GalileoOsnmaFeederTest {
    private fun fixture(): TestVectorFile = TestVectorFile.read(
        listOf(File(FIXTURE), File("app", FIXTURE), File("app/android/app", FIXTURE)).first { it.isFile },
    )

    @Test
    fun androidPagesTimedFromTheGnssClockAuthenticateTheTestVectorSatellites() {
        val vector = fixture()
        val osnma = Osnma.fromMerkleTree(hexToBytes(CONFIGURATION_1_ROOT), OsnmaPublicKey.fromSec1(1, hexToBytes(CONFIGURATION_1_KEY)))
        val feeder = GalileoOsnmaFeeder(osnma)
        val verdicts = mutableMapOf<PageVerdict, Int>()
        for (pageIndex in 0 until vector.pageCount) {
            val transmitted = vector.startGst.addSeconds(2 * pageIndex)
            val pageEndGps = gstSeconds(transmitted) + 2 + GPS_WEEKS_BEFORE_GST * SECONDS_PER_WEEK
            val pageStart = inavPageStart(pageEndGps * 1_000_000_000L + DELIVERY_DELAY_NANOS)
            assertEquals(transmitted, pageStart)
            for (satellite in vector.satellites) {
                val nominal = satellite.pages.getOrNull(pageIndex) ?: continue
                val verdict = feeder.onInavPage(androidPackingOfNominalPage(nominal), satellite.svid, true, pageStart)
                verdicts.merge(verdict, 1, Int::plus)
            }
        }
        val observation = feeder.observation(0)
        assertTrue("verdicts $verdicts", (verdicts[PageVerdict.FED] ?: 0) > 0)
        assertTrue(observation.tagsVerified > 0)
        assertEquals(0, observation.tagsFailed)
        assertTrue("authenticated ${observation.authenticatedSvns}", observation.authenticatedSvns.size >= 5)
    }

    @Test
    fun pagesFailingParityOrFromUnknownSatellitesAreNotFed() {
        val feeder = GalileoOsnmaFeeder(Osnma.fromMerkleTree(hexToBytes(CONFIGURATION_1_ROOT), null))
        val page = androidPackingOfNominalPage(fixture().satellites.first().pages.first())
        val start = fixture().startGst
        assertEquals(PageVerdict.BAD_PARITY, feeder.onInavPage(page, 2, false, start))
        assertEquals(PageVerdict.UNKNOWN_SATELLITE, feeder.onInavPage(page, 40, true, start))
        assertEquals(PageVerdict.MALFORMED, feeder.onInavPage(ByteArray(5), 2, true, start))
        assertEquals(0, feeder.pagesFed)
    }
}
