package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File

class TestVectorsTest {

    private class Scenario(
        val name: String,
        val csvs: List<String>,
        val publicKeyXml: String,
        val merkleTreeXml: String,
    ) {
        constructor(name: String, csv: String, publicKeyXml: String, merkleTreeXml: String) :
            this(name, listOf(csv), publicKeyXml, merkleTreeXml)
    }

    private val configuration1 = Scenario(
        name = "configuration_1",
        csv = "configuration_1/16_AUG_2023_GST_05_00_01.csv",
        publicKeyXml = "configuration_1/OSNMA_PublicKey.xml",
        merkleTreeXml = "configuration_1/OSNMA_MerkleTree.xml",
    )

    private val configuration2 = Scenario(
        name = "configuration_2",
        csv = "configuration_2/27_JUL_2023_GST_00_00_01.csv",
        publicKeyXml = "configuration_2_pubk_kroot/OSNMA_PublicKey_2.xml",
        merkleTreeXml = "configuration_2/OSNMA_MerkleTree.xml",
    )

    private val publicKeyRevocationStep3WithP521 = Scenario(
        name = "pkrev_step3 (P-521 PKID 9)",
        csv = "pkrev_step3/07_OCT_2023_GST_10_30_01.csv",
        publicKeyXml = "pkrev_step3/OSNMA_PublicKey_PKID_9.xml",
        merkleTreeXml = "pkrev_step3/OSNMA_MerkleTree.xml",
    )

    private val chainRenewal = Scenario(
        name = "eoc_step1+eoc_step2",
        csvs = listOf("eoc_step1/06_OCT_2023_GST_16_45_01.csv", "eoc_step2/06_OCT_2023_GST_18_30_01.csv"),
        publicKeyXml = "eoc_step1/OSNMA_PublicKey_PKID_7.xml",
        merkleTreeXml = "eoc_step1/OSNMA_MerkleTree.xml",
    )

    private val chainRevocation = Scenario(
        name = "crev_step1..3",
        csvs = listOf(
            "crev_step1/06_OCT_2023_GST_21_45_01.csv",
            "crev_step2/06_OCT_2023_GST_23_30_01.csv",
            "crev_step3/07_OCT_2023_GST_00_30_01.csv",
        ),
        publicKeyXml = "eoc_step1/OSNMA_PublicKey_PKID_7.xml",
        merkleTreeXml = "eoc_step1/OSNMA_MerkleTree.xml",
    )

    private val publicKeyRenewal = Scenario(
        name = "npk_step1..3",
        csvs = listOf(
            "npk_step1/07_OCT_2023_GST_02_45_01.csv",
            "npk_step2/07_OCT_2023_GST_03_45_01.csv",
            "npk_step3/07_OCT_2023_GST_04_45_01.csv",
        ),
        publicKeyXml = "eoc_step1/OSNMA_PublicKey_PKID_7.xml",
        merkleTreeXml = "eoc_step1/OSNMA_MerkleTree.xml",
    )

    private val alertMessage = Scenario(
        name = "oam_step1",
        csv = "oam_step1/07_OCT_2023_GST_18_45_01.csv",
        publicKeyXml = "oam_step1/OSNMA_PublicKey_1.xml",
        merkleTreeXml = "oam_step1/OSNMA_MerkleTree.xml",
    )

    private class Run(val osnma: Osnma, val counters: FeedCounters, val authenticatedSvns: List<Int>, val endGst: Gst)

    private fun file(relative: String): File {
        val root = TestVectorMaterial.vectorsRoot()
        assumeTrue("OSNMA test vectors not downloaded to app/android/build/osnma-test-vectors", root != null)
        val file = File(root, relative)
        assumeTrue("missing test vector file $relative", file.isFile)
        return file
    }

    private fun run(scenario: Scenario, tamperer: PageTamperer? = null, onlySlowMac: Boolean = false): Run {
        val vectors = scenario.csvs.map { TestVectorFile.read(file(it)) }
        val osnma = Osnma.fromMerkleTree(
            TestVectorMaterial.merkleTreeRoot(file(scenario.merkleTreeXml)),
            TestVectorMaterial.publicKey(file(scenario.publicKeyXml)),
            onlySlowMac,
        )
        val counters = FeedCounters()
        vectors.forEach { feedTestVector(osnma, it, counters, tamperer = tamperer) }
        val svids = vectors.flatMap { vector -> vector.satellites.map { it.svid } }.distinct()
        val authenticated = svids.filter { osnma.cedAndStatus(it) != null }
        val last = vectors.last()
        val endGst = last.startGst.addSeconds(2 * (last.pageCount - 1))
        println("${scenario.name}: ${vectors.joinToString { "${it.startGst} ${it.satellites.size} SVs x ${it.pageCount} pages" }}")
        println("${scenario.name}: fed ${counters.fed}, skipped even/odd ${counters.invalidEvenOdd}, alert ${counters.alertPages}, dummy ${counters.dummyWords}")
        println("${scenario.name}: ${osnma.stats}")
        println("${scenario.name}: authenticated CED for SVNs $authenticated, timing ${osnma.timingParameters()?.let { "E${it.svn} at ${it.gst}" }}, last page $endGst")
        osnma.events.takeLast(15).forEach { println("${scenario.name}: event $it") }
        return Run(osnma, counters, authenticated, endGst)
    }

    private fun assertCleanAuthentication(run: Run) {
        val stats = run.osnma.stats
        assertTrue("KROOT verified", stats.krootVerified)
        assertTrue("tags verified", stats.tagsVerified > 0)
        assertEquals("tags failed", 0, stats.tagsFailed)
        assertEquals("TESLA keys failed", 0, stats.teslaKeysFailed)
        assertTrue("TESLA keys verified", stats.teslaKeysVerified > 0)
        assertEquals("MACSEQ failed", 0, stats.macseqFailed)
        assertEquals("ADKD failed", 0, stats.adkdFailed)
        assertEquals("KROOT failed", 0, stats.krootFailed)
        assertTrue("authenticated CED for several SVNs: ${run.authenticatedSvns}", run.authenticatedSvns.size >= 5)
        assertNotNull(stats.lastAuthenticatedGst)
        assertNotNull("authenticated ADKD4 timing parameters", run.osnma.timingParameters())
        val ced = run.osnma.cedAndStatus(run.authenticatedSvns.first())!!
        assertEquals(CED_AND_STATUS_BITS, ced.bitLength)
        assertTrue(ced.authBits >= MIN_AUTHBITS)
        assertAuthenticatesUntilTheEnd(run)
    }

    private fun assertAuthenticatesUntilTheEnd(run: Run) {
        val lastAuthenticated = run.osnma.stats.lastAuthenticatedGst!!
        assertTrue("last authenticated $lastAuthenticated vs last page ${run.endGst}", run.endGst.subframesDifference(lastAuthenticated) <= 3)
    }

    @Test
    fun configuration1AuthenticatesWithoutErrors() {
        assertCleanAuthentication(run(configuration1))
    }

    @Test
    fun configuration1SlowMacOnlyAuthenticatesThroughAdkd12() {
        val run = run(configuration1, onlySlowMac = true)
        val stats = run.osnma.stats
        assertTrue(stats.tagsVerified > 0)
        assertEquals(0, stats.tagsFailed)
        assertEquals(0, stats.macseqFailed)
        assertTrue("Slow MAC authenticated CED for several SVNs: ${run.authenticatedSvns}", run.authenticatedSvns.size >= 5)
        assertNull("ADKD4 is not part of Slow MAC", run.osnma.timingParameters())
    }

    @Test
    fun configuration2AuthenticatesWithoutErrors() {
        assertCleanAuthentication(run(configuration2))
    }

    @Test
    fun publicKeyRevocationStep3VerifiesP521Kroot() {
        assertCleanAuthentication(run(publicKeyRevocationStep3WithP521))
    }

    @Test
    fun flippedAdkd0BitOfOneSatelliteFailsOnlyThatSatellitesTags() {
        val vector = TestVectorFile.read(file(configuration1.csvs.single()))
        val target = vector.satellites.first().svid
        val flippedWordBit = 40
        val nominalPageBit = 2 + flippedWordBit
        val flipWord2BitOfTarget = PageTamperer { svid, page ->
            val wordType = BitString.of(page, 2, 6).load().toInt()
            if (svid == target && wordType == 2) page.setBitAt(nominalPageBit, !page.bitAt(nominalPageBit))
        }
        val tampered = run(configuration1, tamperer = flipWord2BitOfTarget)
        val stats = tampered.osnma.stats
        assertTrue("tags failed", stats.tagsFailed > 0)
        assertEquals(setOf(target), stats.tagsFailedBySvn.keys)
        assertTrue((stats.tagsFailedBySvn[target] ?: 0) > 0)
        assertNull("tampered CED must not authenticate", tampered.osnma.cedAndStatus(target))
        assertFalse(target in tampered.authenticatedSvns)
        assertTrue("other satellites still authenticate", tampered.authenticatedSvns.size >= 5)
        assertEquals(0, stats.teslaKeysFailed)
        assertEquals(0, stats.macseqFailed)
        assertTrue(stats.krootVerified)
    }

    @Test
    fun chainRenewalKeepsAuthenticatingAcrossTheChainSwitch() {
        val run = run(chainRenewal)
        val stats = run.osnma.stats
        val keyFailuresBeforeTheNewKrootArrivesAtMost = 26
        assertTrue(stats.krootVerified)
        assertTrue(stats.krootsVerified > 1)
        assertEquals(0, stats.tagsFailed)
        assertEquals(0, stats.krootFailed)
        assertEquals(0, stats.macseqFailed)
        assertTrue(stats.teslaKeysFailed <= keyFailuresBeforeTheNewKrootArrivesAtMost)
        assertAuthenticatesUntilTheEnd(run)
    }

    @Test
    fun chainRevocationAuthenticatesWithoutErrors() {
        val run = run(chainRevocation)
        assertCleanAuthentication(run)
        assertTrue(run.osnma.events.any { it.contains("revoking TESLA key") })
    }

    @Test
    fun publicKeyRenewalMovesToTheMerkleVerifiedKey() {
        val run = run(publicKeyRenewal)
        assertCleanAuthentication(run)
        assertTrue(run.osnma.stats.publicKeysVerified > 0)
        assertEquals(0, run.osnma.stats.merkleProofsFailed)
        assertTrue(run.osnma.events.any { it.contains("verified KROOT with public key id 8") })
    }

    @Test
    fun alertMessageDeletesTheCryptographicMaterial() {
        val stats = run(alertMessage).osnma.stats
        assertEquals(1, stats.alertMessages)
        assertFalse(stats.krootVerified)
        assertEquals("dont-use", stats.nmaStatus)
        assertTrue(stats.tagsVerified > 0)
        assertEquals(0, stats.tagsFailed)
        assertEquals(0, stats.merkleProofsFailed)
    }
}
