package ua.emergencysky.alerts.osnma

import java.io.File
import java.time.Duration
import java.time.LocalDateTime
import java.time.format.DateTimeFormatterBuilder
import java.util.Locale

internal class SatellitePages(val svid: Int, val pages: List<ByteArray>)

internal class TestVectorFile(val startGst: Gst, val satellites: List<SatellitePages>) {
    val pageCount: Int get() = satellites.maxOf { it.pages.size }

    companion object {
        private const val NOMINAL_PAGE_BYTES = 30
        private val GST_EPOCH = LocalDateTime.of(1999, 8, 22, 0, 0, 0)
        private val FILE_NAME_FORMAT = DateTimeFormatterBuilder()
            .parseCaseInsensitive()
            .appendPattern("dd_MMM_yyyy_'GST'_HH_mm_ss'.csv'")
            .toFormatter(Locale.ENGLISH)

        fun startGstOf(fileName: String): Gst {
            val start = LocalDateTime.parse(fileName, FILE_NAME_FORMAT)
            return Gst.fromSecondsSinceGstEpoch(Duration.between(GST_EPOCH, start).seconds)
        }

        fun read(file: File): TestVectorFile {
            val satellites = file.readLines().drop(1).filter { it.isNotBlank() }.map { line ->
                val fields = line.split(',')
                val bits = fields[1].trim().toInt()
                val data = hexToBytes(fields[2].trim())
                require(bits % 240 == 0 && data.size == bits / 8) { "malformed test vector row for SV ${fields[0]}" }
                SatellitePages(fields[0].trim().toInt(), (0 until data.size / NOMINAL_PAGE_BYTES).map {
                    data.copyOfRange(it * NOMINAL_PAGE_BYTES, (it + 1) * NOMINAL_PAGE_BYTES)
                })
            }
            return TestVectorFile(startGstOf(file.name), satellites)
        }
    }
}

internal class FeedCounters {
    var fed = 0
    var invalidEvenOdd = 0
    var alertPages = 0
    var dummyWords = 0
}

internal fun interface PageTamperer {
    fun tamper(svid: Int, nominalPage240: ByteArray)
}

internal fun feedTestVector(
    osnma: Osnma,
    vector: TestVectorFile,
    counters: FeedCounters = FeedCounters(),
    firstPage: Int = 0,
    pageLimit: Int = Int.MAX_VALUE,
    tamperer: PageTamperer? = null,
): FeedCounters {
    val lastPage = minOf(vector.pageCount.toLong(), firstPage.toLong() + pageLimit).toInt()
    for (pageIndex in firstPage until lastPage) {
        val gst = vector.startGst.addSeconds(2 * pageIndex)
        for (satellite in vector.satellites) {
            val nominal = satellite.pages.getOrNull(pageIndex)?.copyOf() ?: continue
            tamperer?.tamper(satellite.svid, nominal)
            val androidData = androidPackingOfNominalPage(nominal)
            val page = splitAndroidGalileoInav(androidData) ?: error("adapter rejected a 29-byte page")
            when {
                !page.evenOddValid -> counters.invalidEvenOdd += 1
                androidData.bitAt(1) || androidData.bitAt(AndroidInavLayout.PAGE_PART_BITS + 1) -> counters.alertPages += 1
                inavWordType(page.word) == DUMMY_WORD_TYPE -> counters.dummyWords += 1
                else -> {
                    osnma.feedInav(page.word, satellite.svid, gst, InavBand.E1B)
                    osnma.feedOsnma(page.osnma, satellite.svid, gst)
                    counters.fed += 1
                }
            }
        }
    }
    return counters
}

internal const val DUMMY_WORD_TYPE = 63

internal object TestVectorMaterial {
    private val pkidPattern = Regex("<PKID>(\\d+)</PKID>")
    private val pointPattern = Regex("<point>([0-9A-Fa-f]+)</point>")
    private val rootPattern = Regex("<TreeNode><j>4</j><i>0</i><lengthInBits>256</lengthInBits><x_ji>([0-9A-Fa-f]{64})</x_ji>")

    fun vectorsRoot(): File? = listOfNotNull(
        System.getenv("OSNMA_TEST_VECTORS")?.let(::File),
        File("../build/osnma-test-vectors"),
        File("build/osnma-test-vectors"),
        File("app/android/build/osnma-test-vectors"),
    ).firstOrNull { it.isDirectory }

    fun publicKey(xml: File): OsnmaPublicKey {
        val text = xml.readText()
        val id = pkidPattern.find(text)!!.groupValues[1].toInt()
        return OsnmaPublicKey.fromSec1(id, hexToBytes(pointPattern.find(text)!!.groupValues[1]))
    }

    fun merkleTreeRoot(xml: File): ByteArray = hexToBytes(rootPattern.find(xml.readText())!!.groupValues[1])
}
