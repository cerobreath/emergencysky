package ua.emergencysky.alerts.osnma

internal class CompletedSubframe(val hkroot: ByteArray, val mack: ByteArray, val gst: Gst)

internal class CollectSubframe {
    private val hkroot = Array(NUM_SVNS) { ByteArray(HKROOT_MESSAGE_BYTES) }
    private val mack = Array(NUM_SVNS) { ByteArray(MACK_MESSAGE_BYTES) }
    private val numValid = IntArray(NUM_SVNS)
    private var wn = 0
    private var subframe = 0

    fun feed(osnmaData: ByteArray, svn: Svn, gst: Gst): CompletedSubframe? {
        require(osnmaData.size == OSNMA_DATA_MESSAGE_BYTES)
        val wordNumber = (gst.tow / 2) % WORDS_PER_SUBFRAME
        val gstSubframe = gst.tow / Gst.SECONDS_PER_SUBFRAME
        if (gst.wn != wn || gstSubframe != subframe) {
            wn = gst.wn
            subframe = gstSubframe
            numValid.fill(0)
        }
        val svnIndex = svn.number - 1
        if (wordNumber != numValid[svnIndex]) return null
        val valid = numValid[svnIndex]
        osnmaData.copyInto(hkroot[svnIndex], valid * HKROOT_SECTION_BYTES, 0, HKROOT_SECTION_BYTES)
        osnmaData.copyInto(mack[svnIndex], valid * MACK_SECTION_BYTES, HKROOT_SECTION_BYTES, OSNMA_DATA_MESSAGE_BYTES)
        numValid[svnIndex] += 1
        if (numValid[svnIndex] != WORDS_PER_SUBFRAME) return null
        return CompletedSubframe(hkroot[svnIndex].copyOf(), mack[svnIndex].copyOf(), Gst(wn, subframe * Gst.SECONDS_PER_SUBFRAME))
    }
}
