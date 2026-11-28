package ua.emergencysky.alerts.osnma

internal const val MIN_AUTHBITS = 40
internal const val CED_AND_STATUS_BITS = 549
internal const val TIMING_PARAMETERS_BITS = 141
private const val CED_AND_STATUS_WORDS = 5
private const val TIMING_PARAMETERS_WORDS = 2
private const val NEVER_RECEIVED_AGE = 255
private const val MAX_AUTHBITS = 0xFFFF

internal class NavMessageData(val data: BitString, val authBits: Int, val gst: Gst, val svn: Svn)

internal abstract class NavDataSlot(private val bitCount: Int, wordCount: Int) {
    val data = ByteArray((bitCount + 7) / 8)
    val age = IntArray(wordCount) { NEVER_RECEIVED_AGE }
    var svn: Svn? = null
    var authBits = 0

    fun reset() {
        age.fill(NEVER_RECEIVED_AGE)
        authBits = 0
        svn = null
    }

    fun maxAge(): Int = age.max()

    fun minAge(): Int = age.min()

    fun messageBits(): BitString = BitString.of(data, 0, bitCount)

    fun sameMessageAs(other: NavDataSlot): Boolean = svn == other.svn && data.contentEquals(other.data)

    fun addAuthBits(tag: BitString) {
        authBits = minOf(authBits + tag.size, MAX_AUTHBITS)
    }

    fun resetAuthBits() {
        authBits = 0
    }

    fun increaseAge() {
        for (index in age.indices) age[index] = minOf(age[index] + 1, NEVER_RECEIVED_AGE)
    }

    fun copyFrom(other: NavDataSlot) {
        other.data.copyInto(data)
        other.age.copyInto(age)
        svn = other.svn
        authBits = other.authBits
    }

    protected fun claimFor(newSvn: Svn) {
        when (svn) {
            newSvn -> Unit
            null -> svn = newSvn
            else -> {
                reset()
                svn = newSvn
            }
        }
    }

    protected fun copyWord(destinationFrom: Int, destinationUntil: Int, word: ByteArray, sourceFrom: Int, wordIndex: Int) {
        age[wordIndex] = 0
        val length = destinationUntil - destinationFrom
        val source = BitString.of(word, sourceFrom, length)
        if (BitString.of(data, destinationFrom, length) != source) {
            source.copyInto(data, destinationFrom)
            authBits = 0
        }
    }
}

internal class CedAndStatus : NavDataSlot(CED_AND_STATUS_BITS, CED_AND_STATUS_WORDS) {
    fun feed(word: ByteArray, newSvn: Svn) {
        claimFor(newSvn)
        when (inavWordType(word)) {
            1 -> copyWord(0, 120, word, 6, 0)
            2 -> copyWord(120, 240, word, 6, 1)
            3 -> copyWord(240, 362, word, 6, 2)
            4 -> copyWord(362, 482, word, 6, 3)
            5 -> copyWord(482, 549, word, 6, 4)
        }
    }
}

internal class TimingParameters : NavDataSlot(TIMING_PARAMETERS_BITS, TIMING_PARAMETERS_WORDS) {
    fun feed(word: ByteArray, newSvn: Svn, band: InavBand) {
        claimFor(newSvn)
        if (band != InavBand.E1B) return
        when (inavWordType(word)) {
            6 -> copyWord(0, 99, word, 6, 0)
            10 -> copyWord(99, 141, word, 86, 1)
        }
    }
}

internal fun inavWordType(word: ByteArray): Int = word.unsignedAt(0) ushr 2

internal class CollectNavMessage(
    private val storage: StorageSize = StorageSize.FULL,
    private val recorder: OsnmaRecorder = OsnmaRecorder(),
) {
    private val cedAndStatus = Array(storage.navMessageDepth * storage.numSats) { CedAndStatus() }
    private val timingParameters = Array(storage.navMessageDepth * storage.numSats) { TimingParameters() }
    private val gsts = arrayOfNulls<Gst>(storage.navMessageDepth)
    private var writePointer = 0

    fun feed(word: ByteArray, svn: Svn, gst: Gst, band: InavBand) {
        require(word.size == INAV_WORD_BYTES)
        adjustWritePointer(gst.subframeStart())
        bestSlotFor(rowOf(cedAndStatus, writePointer), svn).feed(word, svn)
        bestSlotFor(rowOf(timingParameters, writePointer), svn).feed(word, svn, band)
    }

    private fun <T : NavDataSlot> bestSlotFor(row: List<T>, svn: Svn): T {
        var best = row.first()
        var bestScore = Int.MIN_VALUE
        for (slot in row) {
            val score = when (slot.svn) {
                svn -> NEVER_RECEIVED_AGE + 2
                null -> NEVER_RECEIVED_AGE + 1
                else -> slot.maxAge()
            }
            if (score >= bestScore) {
                best = slot
                bestScore = score
            }
        }
        return best
    }

    private fun adjustWritePointer(gst: Gst) {
        val current = gsts[writePointer]
        if (current != null && current != gst) {
            val newPointer = (writePointer + 1) % storage.navMessageDepth
            copyRow(cedAndStatus, writePointer, newPointer)
            copyRow(timingParameters, writePointer, newPointer)
            writePointer = newPointer
            rowOf(cedAndStatus, writePointer).forEach { it.increaseAge() }
            rowOf(timingParameters, writePointer).forEach { it.increaseAge() }
        }
        gsts[writePointer] = gst
    }

    private fun <T : NavDataSlot> rowOf(slots: Array<T>, row: Int): List<T> =
        slots.asList().subList(row * storage.numSats, (row + 1) * storage.numSats)

    private fun <T : NavDataSlot> copyRow(slots: Array<T>, from: Int, to: Int) {
        for (index in 0 until storage.numSats) {
            slots[to * storage.numSats + index].copyFrom(slots[from * storage.numSats + index])
        }
    }

    fun cedAndStatus(svn: Svn): NavMessageData? = latestAuthenticated(cedAndStatus, svn)

    fun timingParameters(svn: Svn): NavMessageData? = latestAuthenticated(timingParameters, svn)

    private fun <T : NavDataSlot> latestAuthenticated(slots: Array<T>, svn: Svn): NavMessageData? {
        val depth = storage.navMessageDepth
        for (step in 0 until depth) {
            val row = (depth + writePointer - step) % depth
            for (item in rowOf(slots, row)) {
                if (item.svn == svn && item.authBits >= MIN_AUTHBITS) {
                    val gst = gsts[row]!!.addSubframes(-item.minAge())
                    return NavMessageData(item.messageBits(), item.authBits, gst, svn)
                }
            }
        }
        return null
    }

    private fun findGst(gst: Gst): Int? {
        require(gst.isSubframeStart)
        return gsts.indexOfFirst { it == gst }.takeIf { it >= 0 }
    }

    private fun <T : NavDataSlot> find(slots: Array<T>, svn: Svn, gst: Gst): T? {
        val row = findGst(gst) ?: return null
        return rowOf(slots, row).firstOrNull { it.svn == svn }
    }

    fun processMack(mack: Mack<Validated>, key: Key<Validated>, prna: Svn, gstMack: Gst, nmaStatus: NmaStatus) {
        val gstNavmessage = gstMack.addSeconds(-Gst.SECONDS_PER_SUBFRAME)
        if (mack.cop == 0) {
            validateDummyTag(key, mack.tag0, Adkd.INAV_CED, gstMack, prna.number, prna, 0, nmaStatus, CED_AND_STATUS_BITS)
        } else {
            val navdata = find(cedAndStatus, prna, gstNavmessage)
            if (navdata != null && minOf(navdata.maxAge() + 1, NEVER_RECEIVED_AGE) <= mack.cop) {
                validateTag(key, mack.tag0, Adkd.INAV_CED, gstMack, prna.number, prna, 0, nmaStatus, navdata, cedAndStatus)
            }
        }

        for (index in 1 until mack.numTags) {
            val tag = mack.tagAndInfo(index)
            val prnd = tag.prnd.asFieldValue()
            if (prnd == null) {
                recorder.otherError("could not obtain PRND from tag $tag (auth by $prna at $gstMack)")
                continue
            }
            when (tag.adkd) {
                Adkd.INAV_CED, Adkd.INAV_TIMING -> {
                    val prndSvn = Svn.of(prnd)
                    if (prndSvn == null) {
                        recorder.otherError("invalid PRND ${tag.prnd} for ADKD ${tag.adkd} (auth by $prna at $gstMack)")
                        continue
                    }
                    val isCed = tag.adkd == Adkd.INAV_CED
                    if (tag.cop == 0) {
                        val length = if (isCed) CED_AND_STATUS_BITS else TIMING_PARAMETERS_BITS
                        validateDummyTag(key, tag.tag, tag.adkd, gstMack, prnd, prna, index, nmaStatus, length)
                    } else if (isCed) {
                        val navdata = find(cedAndStatus, prndSvn, gstNavmessage)
                        if (navdata != null && minOf(navdata.maxAge() + 1, NEVER_RECEIVED_AGE) <= tag.cop) {
                            validateTag(key, tag.tag, tag.adkd, gstMack, prnd, prna, index, nmaStatus, navdata, cedAndStatus)
                        }
                    } else {
                        val navdata = find(timingParameters, prndSvn, gstNavmessage)
                        if (navdata != null && minOf(navdata.maxAge() + 1, NEVER_RECEIVED_AGE) <= tag.cop) {
                            validateTag(key, tag.tag, tag.adkd, gstMack, prnd, prna, index, nmaStatus, navdata, timingParameters)
                        }
                    }
                }
                Adkd.SLOW_MAC -> Unit
                Adkd.RESERVED -> recorder.otherError("reserved ADKD in tag $tag (auth by $prna at $gstMack)")
            }
        }
    }

    fun processMackSlowMac(mack: Mack<Validated>, key: Key<Validated>, prna: Svn, gstMack: Gst, nmaStatus: NmaStatus) {
        val gstNavmessage = gstMack.addSeconds(-Gst.SECONDS_PER_SUBFRAME)
        for (index in 1 until mack.numTags) {
            val tag = mack.tagAndInfo(index)
            if (tag.adkd != Adkd.SLOW_MAC) continue
            val prnd = tag.prnd.asFieldValue()
            if (prnd == null) {
                recorder.otherError("could not obtain PRND from tag $tag (auth by $prna at $gstMack)")
                continue
            }
            val prndSvn = Svn.of(prnd)
            if (prndSvn == null) {
                recorder.otherError("invalid PRND ${tag.prnd} for Slow MAC tag $tag (auth by $prna at $gstMack)")
                continue
            }
            if (tag.cop == 0) {
                validateDummyTag(key, tag.tag, tag.adkd, gstMack, prnd, prna, index, nmaStatus, CED_AND_STATUS_BITS)
            } else {
                val navdata = find(cedAndStatus, prndSvn, gstNavmessage)
                if (navdata != null && minOf(navdata.maxAge() + 1, NEVER_RECEIVED_AGE) <= tag.cop) {
                    validateTag(key, tag.tag, tag.adkd, gstMack, prnd, prna, index, nmaStatus, navdata, cedAndStatus)
                }
            }
        }
    }

    private fun validateTag(
        key: Key<Validated>,
        tag: BitString,
        adkd: Adkd,
        gstTag: Gst,
        prnd: Int,
        prna: Svn,
        tagIndex: Int,
        nmaStatus: NmaStatus,
        navdata: NavDataSlot,
        slotsToCredit: Array<out NavDataSlot>,
    ): Boolean {
        val message = navdata.messageBits()
        val verified = if (tagIndex == 0) {
            key.validateTag0(tag, gstTag, prna, nmaStatus, message)
        } else {
            key.validateTag(tag, gstTag, prnd, prna, tagIndex + 1, nmaStatus, message)
        }
        recorder.tagChecked(verified, dummy = false, prnd = prnd)
        if (verified) {
            if (nmaStatus == NmaStatus.OPERATIONAL || nmaStatus == NmaStatus.TEST) {
                val authenticated = NavDataSnapshot(navdata)
                for (slot in slotsToCredit) {
                    if (authenticated.matches(slot)) slot.addAuthBits(tag)
                }
            }
        } else {
            recorder.error("${svnLabel(prnd)} $adkd at $gstTag tag$tagIndex wrong (auth by $prna)")
        }
        return verified
    }

    private class NavDataSnapshot(source: NavDataSlot) {
        private val svn = source.svn
        private val data = source.data.copyOf()

        fun matches(slot: NavDataSlot): Boolean = slot.svn == svn && slot.data.contentEquals(data)
    }

    private fun validateDummyTag(
        key: Key<Validated>,
        tag: BitString,
        adkd: Adkd,
        gstTag: Gst,
        prnd: Int,
        prna: Svn,
        tagIndex: Int,
        nmaStatus: NmaStatus,
        navdataLengthBits: Int,
    ): Boolean {
        val verified = if (tagIndex == 0) {
            key.validateTag0Dummy(tag, gstTag, prna, nmaStatus, navdataLengthBits)
        } else {
            key.validateTagDummy(tag, gstTag, prnd, prna, tagIndex + 1, nmaStatus, navdataLengthBits)
        }
        recorder.tagChecked(verified, dummy = true, prnd = prnd)
        if (!verified) recorder.error("${svnLabel(prnd)} $adkd at $gstTag dummy tag$tagIndex wrong (auth by $prna)")
        return verified
    }

    fun resetAuthBits() {
        cedAndStatus.forEach { it.resetAuthBits() }
        timingParameters.forEach { it.resetAuthBits() }
    }

    fun latestAuthenticatedGst(): Gst? = Svn.all
        .flatMap { listOfNotNull(cedAndStatus(it)?.gst, timingParameters(it)?.gst) }
        .maxOrNull()

    private fun svnLabel(prnd: Int): String = "E" + prnd.toString().padStart(2, '0')
}
