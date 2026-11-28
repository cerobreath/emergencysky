package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class CommittedFixtureTest {

    private val configuration1PublicKeyId = 1
    private val configuration1PublicKeySec1 = "0374A925CFA0FF1805E5C5A58FDBA31BF0145D5B5BE2F062D3F8BB2EE98F0F6DB0"
    private val configuration1MerkleTreeRoot = "0E63F552C8021709043C239032EFFE941BF22C8389032F5F2701E0FBC80148B8"
    private val fixturePath = "src/test/java/ua/emergencysky/alerts/osnma/fixtures/16_AUG_2023_GST_05_00_01.csv"

    private fun fixture(): TestVectorFile {
        val file = listOf(File(fixturePath), File("app", fixturePath), File("app/android/app", fixturePath))
            .first { it.isFile }
        return TestVectorFile.read(file)
    }

    private fun freshOsnma() = Osnma.fromMerkleTree(
        hex(configuration1MerkleTreeRoot),
        OsnmaPublicKey.fromSec1(configuration1PublicKeyId, hex(configuration1PublicKeySec1)),
    )

    @Test
    fun fourSubframesOfConfiguration1ReachTagVerification() {
        val vector = fixture()
        assertEquals(Gst(1251, 277201), vector.startGst)
        val osnma = freshOsnma()
        val counters = feedTestVector(osnma, vector)
        val stats = osnma.stats
        val authenticated = vector.satellites.map { it.svid }.filter { osnma.cedAndStatus(it) != null }
        println("fixture: fed ${counters.fed}, $stats, authenticated $authenticated")
        assertEquals("test", stats.nmaStatus)
        assertTrue(stats.krootVerified)
        assertTrue(stats.teslaKeysVerified > 0)
        assertTrue(stats.tagsVerified > 0)
        assertEquals(0, stats.tagsFailed)
        assertEquals(0, stats.teslaKeysFailed)
        assertEquals(0, stats.macseqFailed)
        assertTrue("authenticated CED for several SVNs: $authenticated", authenticated.size >= 5)
        assertNotNull(stats.lastAuthenticatedGst)
    }

    @Test
    fun fixtureWithOneFlippedNavigationBitFailsThatSatellite() {
        val vector = fixture()
        val target = vector.satellites.first().svid
        val osnma = freshOsnma()
        feedTestVector(osnma, vector, tamperer = { svid, page ->
            if (svid == target && BitString.of(page, 2, 6).load().toInt() == 2) page.setBitAt(42, !page.bitAt(42))
        })
        val stats = osnma.stats
        assertTrue(stats.tagsFailed > 0)
        assertEquals(setOf(target), stats.tagsFailedBySvn.keys)
        assertNull(osnma.cedAndStatus(target))
    }

    @Test
    fun wrongPublicKeyNeverVerifiesTheKroot() {
        val osnma = Osnma.fromPublicKey(OsnmaKeys.publicKey().let { OsnmaPublicKey.fromSec1(configuration1PublicKeyId, it.sec1) })
        feedTestVector(osnma, fixture())
        val stats = osnma.stats
        assertTrue(!stats.krootVerified)
        assertTrue(stats.krootFailed > 0)
        assertEquals(0, stats.tagsVerified)
    }
}
