package ua.emergencysky.alerts.osnma

internal enum class HashFunction { SHA256, SHA3_256 }

internal enum class MacFunction { HMAC_SHA256, CMAC_AES }

internal enum class ChainError { RESERVED_FIELD }

internal sealed interface AdkdCheckError {
    data class MacLT(val error: MacLTError) : AdkdCheckError
    data object WrongAdkd : AdkdCheckError
    data object WrongPrnd : AdkdCheckError
}

internal sealed interface MacseqCheckError {
    data class MacLT(val error: MacLTError) : MacseqCheckError
    data object WrongMacseq : MacseqCheckError
}

internal enum class KeyValidationError { WRONG_ONE_WAY_FUNCTION, DIFFERENT_CHAIN, DOES_NOT_FOLLOW, TOO_MANY_DERIVATIONS }

internal sealed interface KrootValidationError {
    data class WrongDsmKrootChain(val error: ChainError) : KrootValidationError
    data object WrongDsmKrootPadding : KrootValidationError
    data object WrongEcdsa : KrootValidationError
    data object WrongEcdsaKeyType : KrootValidationError
    data object KrootTimeOutsideWeek : KrootValidationError
}

internal data class Chain(
    val id: Int,
    val hashFunction: HashFunction,
    val macFunction: MacFunction,
    val keySizeBytes: Int,
    val tagSizeBits: Int,
    val macLookupTable: Int,
    val alpha: Long,
) {
    val keySizeBits: Int get() = keySizeBytes * 8

    fun validateAdkd(numTag: Int, tag: TagAndInfo<*>, prna: Svn, gstTag: Gst): AdkdCheckError? {
        val msg = (gstTag.tow / Gst.SECONDS_PER_SUBFRAME) % 2
        val slot = when (val lookup = MacLookupTable.entry(macLookupTable, msg, numTag)) {
            is Checked.Ok -> lookup.value
            is Checked.Failed -> return AdkdCheckError.MacLT(lookup.error)
        }
        return when (slot) {
            MacLTSlot.Flex -> null
            is MacLTSlot.Fixed -> {
                val prnd = tag.prnd
                when {
                    tag.adkd != slot.adkd -> AdkdCheckError.WrongAdkd
                    prnd !is Prnd.GalileoSvid -> AdkdCheckError.WrongPrnd
                    slot.authObject == AuthObject.SELF_AUTH && prnd.svid != prna.number -> AdkdCheckError.WrongPrnd
                    prnd.svid in 1..NUM_SVNS -> null
                    else -> AdkdCheckError.WrongPrnd
                }
            }
        }
    }

    companion object {
        fun fromDsmKroot(dsmKroot: DsmKroot): Checked<Chain, ChainError> {
            val hashFunction = when (dsmKroot.hashFunction) {
                HashFunctionField.SHA256 -> HashFunction.SHA256
                HashFunctionField.SHA3_256 -> HashFunction.SHA3_256
                HashFunctionField.RESERVED -> return Checked.Failed(ChainError.RESERVED_FIELD)
            }
            val macFunction = when (dsmKroot.macFunction) {
                MacFunctionField.HMAC_SHA256 -> MacFunction.HMAC_SHA256
                MacFunctionField.CMAC_AES -> MacFunction.CMAC_AES
                MacFunctionField.RESERVED -> return Checked.Failed(ChainError.RESERVED_FIELD)
            }
            val keySizeBits = dsmKroot.keySize() ?: return Checked.Failed(ChainError.RESERVED_FIELD)
            val tagSizeBits = dsmKroot.tagSize() ?: return Checked.Failed(ChainError.RESERVED_FIELD)
            return Checked.Ok(
                Chain(
                    id = dsmKroot.krootChainId,
                    hashFunction = hashFunction,
                    macFunction = macFunction,
                    keySizeBytes = keySizeBits / 8,
                    tagSizeBits = tagSizeBits,
                    macLookupTable = dsmKroot.macLookupTable,
                    alpha = dsmKroot.alpha,
                ),
            )
        }
    }
}

internal class NmaHeader<out V : ValidationState> private constructor(val data: Int) {
    val nmaStatus: NmaStatus get() = NmaStatus.fromField((data ushr 6) and 0x03)
    val chainId: Int get() = (data ushr 4) and 0x03
    val chainAndPubkeyStatus: ChainAndPubkeyStatus get() = ChainAndPubkeyStatus.entries[(data ushr 1) and 0x07]

    fun forceValid(): NmaHeader<Validated> = NmaHeader(data)

    override fun toString(): String =
        "NmaHeader(nmaStatus=$nmaStatus, chainId=$chainId, chainAndPubkeyStatus=$chainAndPubkeyStatus)"

    companion object {
        fun notValidated(data: Int): NmaHeader<NotValidated> = NmaHeader(data and 0xFF)
    }
}

internal class Key<out V : ValidationState> private constructor(
    internal val material: ByteArray,
    val chain: Chain,
    val gstSubframe: Gst,
) {
    val bytes: ByteArray get() = material.copyOf(chain.keySizeBytes)

    fun oneWayFunction(): Key<V> {
        val size = chain.keySizeBytes
        val previousSubframe = gstSubframe.addSeconds(-Gst.SECONDS_PER_SUBFRAME)
        val alphaBytes = ByteArray(6) { (chain.alpha ushr (8 * (5 - it))).toByte() }
        val hash = hash(material.copyOf(size), gstBytes(previousSubframe), alphaBytes)
        return Key(hash.copyOf(MAX_KEY_BYTES).also { it.fill(0, size, MAX_KEY_BYTES) }, chain, previousSubframe)
    }

    fun derive(numDerivations: Int): Key<V> {
        var derived = this
        repeat(numDerivations) { derived = derived.oneWayFunction() }
        return derived
    }

    private fun hash(vararg parts: ByteArray): ByteArray = when (chain.hashFunction) {
        HashFunction.SHA256 -> Sha256.digest(*parts)
        HashFunction.SHA3_256 -> Sha3x256.digest(*parts)
    }

    internal fun mac(message: ByteArray): ByteArray? {
        val key = material.copyOf(chain.keySizeBytes)
        return when (chain.macFunction) {
            MacFunction.HMAC_SHA256 -> HmacSha256.mac(key, message)
            MacFunction.CMAC_AES -> if (key.size == CmacAes128.KEY_BYTES) CmacAes128.mac(key, message) else null
        }
    }

    fun forceValid(): Key<Validated> = Key(material, chain, gstSubframe)

    override fun equals(other: Any?): Boolean =
        other is Key<*> && chain == other.chain && gstSubframe == other.gstSubframe && material.contentEquals(other.material)

    override fun hashCode(): Int = (chain.hashCode() * 31 + gstSubframe.hashCode()) * 31 + material.contentHashCode()

    override fun toString(): String = "Key(data=${bytes.toHex()}, chainId=${chain.id}, gstSubframe=$gstSubframe)"

    companion object {
        const val MAX_KEY_BYTES = 32
        const val MAX_DERIVATIONS = 3000

        fun fromBitString(bits: BitString, gst: Gst, chain: Chain): Key<NotValidated> {
            require(gst.isSubframeStart)
            require(bits.size == chain.keySizeBits)
            val data = ByteArray(MAX_KEY_BYTES)
            bits.copyInto(data, 0)
            return Key(data, chain, gst)
        }

        fun fromSlice(bytes: ByteArray, gst: Gst, chain: Chain): Key<NotValidated> {
            require(gst.isSubframeStart)
            require(bytes.size == chain.keySizeBytes)
            return Key(bytes.copyOf(MAX_KEY_BYTES), chain, gst)
        }

        fun fromDsmKroot(
            nmaHeader: NmaHeader<NotValidated>,
            dsmKroot: DsmKroot,
            publicKey: OsnmaPublicKey,
        ): Checked<Pair<Key<Validated>, NmaHeader<Validated>>, KrootValidationError> {
            val chain = when (val parsed = Chain.fromDsmKroot(dsmKroot)) {
                is Checked.Ok -> parsed.value
                is Checked.Failed -> return Checked.Failed(KrootValidationError.WrongDsmKrootChain(parsed.error))
            }
            if (!dsmKroot.checkPadding(nmaHeader)) return Checked.Failed(KrootValidationError.WrongDsmKrootPadding)
            if (publicKey.ecdsaFunction != dsmKroot.ecdsaFunction()) {
                return Checked.Failed(KrootValidationError.WrongEcdsaKeyType)
            }
            if (!dsmKroot.checkSignature(nmaHeader, publicKey)) return Checked.Failed(KrootValidationError.WrongEcdsa)
            val krootTow = dsmKroot.krootTowh * 3600
            if (krootTow >= Gst.SECONDS_PER_WEEK) return Checked.Failed(KrootValidationError.KrootTimeOutsideWeek)
            val gst = Gst(dsmKroot.krootWn, krootTow).addSeconds(-Gst.SECONDS_PER_SUBFRAME)
            val kroot = fromSlice(dsmKroot.kroot()!!, gst, chain).forceValid()
            return Checked.Ok(kroot to nmaHeader.forceValid())
        }

        internal fun gstBytes(gst: Gst): ByteArray {
            val packed = ((gst.wn.toLong() and 0xFFF) shl 20) or (gst.tow.toLong() and 0xFFFFF)
            return ByteArray(4) { (packed ushr (8 * (3 - it))).toByte() }
        }
    }
}

internal fun Key<Validated>.validateKey(other: Key<*>): Checked<Key<Validated>, KeyValidationError> {
    if (chain != other.chain) return Checked.Failed(KeyValidationError.DIFFERENT_CHAIN)
    if (gstSubframe >= other.gstSubframe) return Checked.Failed(KeyValidationError.DOES_NOT_FOLLOW)
    val derivations = other.gstSubframe.subframesDifference(gstSubframe)
    if (derivations > Key.MAX_DERIVATIONS) return Checked.Failed(KeyValidationError.TOO_MANY_DERIVATIONS)
    val derived = other.derive(derivations)
    check(derived.gstSubframe == gstSubframe)
    val size = chain.keySizeBytes
    return if (derived.material.copyOf(size).contentEquals(material.copyOf(size))) {
        Checked.Ok(other.forceValid())
    } else {
        Checked.Failed(KeyValidationError.WRONG_ONE_WAY_FUNCTION)
    }
}

internal object TagMessage {
    private const val TAG_FIXED_BYTES = 6
    private const val STATUS_BITS = 2
    private const val MAX_NAVDATA_BYTES = 69

    fun withNavdata(gst: Gst, prna: Svn, ctr: Int, nmaStatus: NmaStatus, navdata: BitString): ByteArray {
        val buffer = header(gst, prna, ctr, nmaStatus)
        navdata.copyInto(buffer, TAG_FIXED_BYTES * 8 + STATUS_BITS)
        return buffer.copyOf(TAG_FIXED_BYTES + (STATUS_BITS + navdata.size + 7) / 8)
    }

    fun withDummyNavdata(gst: Gst, prna: Svn, ctr: Int, nmaStatus: NmaStatus, navdataLengthBits: Int): ByteArray =
        header(gst, prna, ctr, nmaStatus).copyOf(TAG_FIXED_BYTES + (STATUS_BITS + navdataLengthBits + 7) / 8)

    private fun header(gst: Gst, prna: Svn, ctr: Int, nmaStatus: NmaStatus): ByteArray {
        val buffer = ByteArray(TAG_FIXED_BYTES + MAX_NAVDATA_BYTES)
        buffer[0] = prna.number.toByte()
        Key.gstBytes(gst).copyInto(buffer, 1)
        buffer[5] = ctr.toByte()
        buffer.storeBits(TAG_FIXED_BYTES * 8, STATUS_BITS, nmaStatus.fieldValue.toLong())
        return buffer
    }
}

internal fun Key<Validated>.validateTag(
    tag: BitString,
    tagGst: Gst,
    prnd: Int,
    prna: Svn,
    ctr: Int,
    nmaStatus: NmaStatus,
    navdata: BitString,
): Boolean = tagMatches(byteArrayOf(prnd.toByte()) + TagMessage.withNavdata(tagGst, prna, ctr, nmaStatus, navdata), tag)

internal fun Key<Validated>.validateTagDummy(
    tag: BitString,
    tagGst: Gst,
    prnd: Int,
    prna: Svn,
    ctr: Int,
    nmaStatus: NmaStatus,
    navdataLengthBits: Int,
): Boolean = tagMatches(
    byteArrayOf(prnd.toByte()) + TagMessage.withDummyNavdata(tagGst, prna, ctr, nmaStatus, navdataLengthBits),
    tag,
)

internal fun Key<Validated>.validateTag0(
    tag0: BitString,
    tagGst: Gst,
    prna: Svn,
    nmaStatus: NmaStatus,
    navdata: BitString,
): Boolean = tagMatches(TagMessage.withNavdata(tagGst, prna, 1, nmaStatus, navdata), tag0)

internal fun Key<Validated>.validateTag0Dummy(
    tag0: BitString,
    tagGst: Gst,
    prna: Svn,
    nmaStatus: NmaStatus,
    navdataLengthBits: Int,
): Boolean = tagMatches(TagMessage.withDummyNavdata(tagGst, prna, 1, nmaStatus, navdataLengthBits), tag0)

private fun Key<Validated>.tagMatches(message: ByteArray, tag: BitString): Boolean {
    val computed = mac(message) ?: return false
    return tag.isPrefixOf(computed)
}

internal fun Key<Validated>.validateMacseq(mack: Mack<*>, prna: Svn, gstMack: Gst): MacseqCheckError? {
    val msg = (gstMack.tow / Gst.SECONDS_PER_SUBFRAME) % 2
    val flexIndices = when (val lookup = MacLookupTable.flexIndices(chain.macLookupTable, msg)) {
        is Checked.Ok -> lookup.value
        is Checked.Failed -> return MacseqCheckError.MacLT(lookup.error)
    }
    if (flexIndices.any { it >= mack.numTags }) return MacseqCheckError.MacLT(MacLTError.INVALID_TAG_NUMBER)
    val tagInfos = flexIndices.map { mack.tagAndInfo(it).tagInfo.toByteArray() }
    val message = concatenate(byteArrayOf(prna.number.toByte()), Key.gstBytes(gstMack), *tagInfos.toTypedArray())
    val computed = mac(message) ?: return MacseqCheckError.WrongMacseq
    val received = BitString.of(byteArrayOf((mack.macseq ushr 4).toByte(), (mack.macseq shl 4).toByte()), 0, Mack.MACSEQ_BITS)
    return if (received.isPrefixOf(computed)) null else MacseqCheckError.WrongMacseq
}
