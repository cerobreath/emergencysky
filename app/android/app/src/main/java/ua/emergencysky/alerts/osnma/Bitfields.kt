package ua.emergencysky.alerts.osnma

internal enum class NmaStatus(val fieldValue: Int, val label: String) {
    RESERVED(0, "unknown"),
    TEST(1, "test"),
    OPERATIONAL(2, "operational"),
    DONT_USE(3, "dont-use"),
    ;

    companion object {
        fun fromField(value: Int): NmaStatus = entries.first { it.fieldValue == value }
    }
}

internal enum class ChainAndPubkeyStatus {
    RESERVED,
    NOMINAL,
    END_OF_CHAIN,
    CHAIN_REVOKED,
    NEW_PUBLIC_KEY,
    PUBLIC_KEY_REVOKED,
    NEW_MERKLE_TREE,
    ALERT_MESSAGE,
}

internal enum class DsmType { KROOT, PKR }

internal class DsmHeader(private val value: Int) {
    val dsmId: Int get() = (value ushr 4) and 0x0F
    val dsmBlockId: Int get() = value and 0x0F
    val dsmType: DsmType get() = if (dsmId >= 12) DsmType.PKR else DsmType.KROOT

    override fun toString(): String = "DsmHeader(dsmId=$dsmId, dsmBlockId=$dsmBlockId)"
}

internal enum class EcdsaFunction { P256_SHA256, P521_SHA512 }

internal sealed interface NewPublicKeyType {
    data class EcdsaKey(val function: EcdsaFunction) : NewPublicKeyType
    data object OsnmaAlertMessage : NewPublicKeyType
    data object Reserved : NewPublicKeyType
}

internal class DsmPkr(val data: ByteArray) {

    fun numberOfBlocks(): Int? {
        val value = data.loadBitsAsInt(0, 4)
        return if (value in 7..10) value + 6 else null
    }

    val messageId: Int get() = data.loadBitsAsInt(4, 4)

    fun intermediateTreeNode(nodeNumber: Int): ByteArray {
        require(nodeNumber in 0 until 4)
        val start = 1 + nodeNumber * MERKLE_TREE_NODE_BYTES
        return data.copyOfRange(start, start + MERKLE_TREE_NODE_BYTES)
    }

    val newPublicKeyType: NewPublicKeyType
        get() = when (data.loadBitsAsInt(1032, 4)) {
            1 -> NewPublicKeyType.EcdsaKey(EcdsaFunction.P256_SHA256)
            3 -> NewPublicKeyType.EcdsaKey(EcdsaFunction.P521_SHA512)
            4 -> NewPublicKeyType.OsnmaAlertMessage
            else -> NewPublicKeyType.Reserved
        }

    val newPublicKeyId: Int get() = data.loadBitsAsInt(1036, 4)

    fun keySize(): Int? = when (val type = newPublicKeyType) {
        is NewPublicKeyType.EcdsaKey -> when (type.function) {
            EcdsaFunction.P256_SHA256 -> 264 / 8
            EcdsaFunction.P521_SHA512 -> 536 / 8
        }
        NewPublicKeyType.OsnmaAlertMessage -> numberOfBlocks()?.let { it * (104 / 8) - 1040 / 8 }
        NewPublicKeyType.Reserved -> null
    }

    fun newPublicKey(): ByteArray? = keySize()?.let { sliceOrNull(NEW_PUBLIC_KEY_START, NEW_PUBLIC_KEY_START + it) }

    fun padding(): ByteArray? {
        val size = keySize() ?: return null
        val blocks = numberOfBlocks() ?: return null
        return sliceOrNull(NEW_PUBLIC_KEY_START + size, blocks * 104 / 8)
    }

    fun merkleTreeLeaf(): ByteArray? = keySize()?.let { sliceOrNull(1032 / 8, NEW_PUBLIC_KEY_START + it) }

    fun checkPadding(merkleTreeRoot: ByteArray): Boolean {
        val padding = padding() ?: return false
        if (padding.isEmpty()) return true
        val leaf = merkleTreeLeaf() ?: return false
        val hash = Sha256.digest(merkleTreeRoot, leaf)
        return padding.size <= hash.size && hash.copyOf(padding.size).contentEquals(padding)
    }

    private fun sliceOrNull(from: Int, until: Int): ByteArray? =
        if (from in 0..until && until <= data.size) data.copyOfRange(from, until) else null

    override fun toString(): String =
        "DsmPkr(numberOfBlocks=${numberOfBlocks()}, messageId=$messageId, newPublicKeyType=$newPublicKeyType, " +
            "newPublicKeyId=$newPublicKeyId, newPublicKey=${newPublicKey()?.toHex()})"

    private companion object {
        const val NEW_PUBLIC_KEY_START = 1040 / 8
    }
}

internal enum class HashFunctionField { SHA256, SHA3_256, RESERVED }

internal enum class MacFunctionField { HMAC_SHA256, CMAC_AES, RESERVED }

internal class DsmKroot(val data: ByteArray) {

    fun numberOfBlocks(): Int? {
        val value = data.loadBitsAsInt(0, 4)
        return if (value in 1..8) value + 6 else null
    }

    val publicKeyId: Int get() = data.loadBitsAsInt(4, 4)
    val krootChainId: Int get() = data.loadBitsAsInt(8, 2)

    val hashFunction: HashFunctionField
        get() = when (data.loadBitsAsInt(12, 2)) {
            0 -> HashFunctionField.SHA256
            2 -> HashFunctionField.SHA3_256
            else -> HashFunctionField.RESERVED
        }

    val macFunction: MacFunctionField
        get() = when (data.loadBitsAsInt(14, 2)) {
            0 -> MacFunctionField.HMAC_SHA256
            1 -> MacFunctionField.CMAC_AES
            else -> MacFunctionField.RESERVED
        }

    fun keySize(): Int? = when (data.loadBitsAsInt(16, 4)) {
        0 -> 96
        1 -> 104
        2 -> 112
        3 -> 120
        4 -> 128
        5 -> 160
        6 -> 192
        7 -> 224
        8 -> 256
        else -> null
    }

    fun tagSize(): Int? = when (data.loadBitsAsInt(20, 4)) {
        5 -> 20
        6 -> 24
        7 -> 28
        8 -> 32
        9 -> 40
        else -> null
    }

    val macLookupTable: Int get() = data.loadBitsAsInt(24, 8)
    val krootWn: Int get() = data.loadBitsAsInt(36, 12)
    val krootTowh: Int get() = data.loadBitsAsInt(48, 8)
    val alpha: Long get() = data.loadBits(56, 48)

    fun kroot(): ByteArray? {
        val sizeBytes = (keySize() ?: return null) / 8
        return if (FIXED_BYTES + sizeBytes <= data.size) data.copyOfRange(FIXED_BYTES, FIXED_BYTES + sizeBytes) else null
    }

    fun ecdsaFunction(): EcdsaFunction? {
        val krootLength = kroot()?.size ?: return null
        val remaining = data.size - FIXED_BYTES - krootLength
        val p256Padding = (BLOCK_BYTES - (krootLength + P256_SIGNATURE_BYTES) % BLOCK_BYTES) % BLOCK_BYTES
        val p521Padding = (BLOCK_BYTES - (krootLength + P521_SIGNATURE_BYTES) % BLOCK_BYTES) % BLOCK_BYTES
        return when (remaining) {
            P256_SIGNATURE_BYTES + p256Padding -> EcdsaFunction.P256_SHA256
            P521_SIGNATURE_BYTES + p521Padding -> EcdsaFunction.P521_SHA512
            else -> null
        }
    }

    fun digitalSignature(): ByteArray? {
        val size = when (ecdsaFunction() ?: return null) {
            EcdsaFunction.P256_SHA256 -> P256_SIGNATURE_BYTES
            EcdsaFunction.P521_SHA512 -> P521_SIGNATURE_BYTES
        }
        val start = FIXED_BYTES + kroot()!!.size
        return data.copyOfRange(start, start + size)
    }

    fun padding(): ByteArray? {
        val signature = digitalSignature() ?: return null
        return data.copyOfRange(FIXED_BYTES + kroot()!!.size + signature.size, data.size)
    }

    fun signatureMessage(nmaHeader: NmaHeader<*>): ByteArray? {
        val end = FIXED_BYTES + (kroot()?.size ?: return null)
        val message = data.copyOf(end)
        message[0] = nmaHeader.data.toByte()
        return message
    }

    fun checkPadding(nmaHeader: NmaHeader<*>): Boolean {
        val message = signatureMessage(nmaHeader) ?: return false
        val signature = digitalSignature() ?: return false
        val padding = padding() ?: return false
        val hash = Sha256.digest(message, signature)
        return padding.size <= hash.size && hash.copyOf(padding.size).contentEquals(padding)
    }

    fun checkSignature(nmaHeader: NmaHeader<NotValidated>, publicKey: OsnmaPublicKey): Boolean {
        val message = signatureMessage(nmaHeader) ?: return false
        val signature = digitalSignature() ?: return false
        return publicKey.verify(message, signature)
    }

    override fun toString(): String =
        "DsmKroot(numberOfBlocks=${numberOfBlocks()}, publicKeyId=$publicKeyId, krootChainId=$krootChainId, " +
            "hashFunction=$hashFunction, macFunction=$macFunction, keySize=${keySize()}, tagSize=${tagSize()}, " +
            "macLookupTable=$macLookupTable, krootWn=$krootWn, krootTowh=$krootTowh, alpha=$alpha, kroot=${kroot()?.toHex()})"

    private companion object {
        const val FIXED_BYTES = 13
        const val BLOCK_BYTES = 13
        const val P256_SIGNATURE_BYTES = 64
        const val P521_SIGNATURE_BYTES = 132
    }
}

internal sealed interface Prnd {
    data class GalileoSvid(val svid: Int) : Prnd
    data object GalileoConstellation : Prnd
    data object Reserved : Prnd

    fun asFieldValue(): Int? = when (this) {
        is GalileoSvid -> svid
        GalileoConstellation -> GALILEO_CONSTELLATION_PRND
        Reserved -> null
    }

    companion object {
        const val GALILEO_CONSTELLATION_PRND = 255
    }
}

internal enum class Adkd { INAV_CED, INAV_TIMING, SLOW_MAC, RESERVED }

internal class TagAndInfo<out V : ValidationState>(private val bits: BitString) {
    val tag: BitString get() = bits.slice(0, bits.size - TAG_INFO_BITS)
    val tagInfo: BitString get() = bits.slice(bits.size - TAG_INFO_BITS, bits.size)

    val prnd: Prnd
        get() = when (val value = bits.load(bits.size - 16, 8).toInt()) {
            in 1..NUM_SVNS -> Prnd.GalileoSvid(value)
            Prnd.GALILEO_CONSTELLATION_PRND -> Prnd.GalileoConstellation
            else -> Prnd.Reserved
        }

    val adkd: Adkd
        get() = when (bits.load(bits.size - 8, 4).toInt()) {
            0 -> Adkd.INAV_CED
            4 -> Adkd.INAV_TIMING
            12 -> Adkd.SLOW_MAC
            else -> Adkd.RESERVED
        }

    val cop: Int get() = bits.load(bits.size - 4, 4).toInt()

    override fun toString(): String = "TagAndInfo(tag=$tag, prnd=$prnd, adkd=$adkd, cop=$cop)"

    companion object {
        const val TAG_INFO_BITS = 16
    }
}

internal sealed interface MackValidationError {
    data class MacseqError(val error: MacseqCheckError) : MackValidationError
    data class WrongAdkd(val tagIndex: Int, val error: AdkdCheckError) : MackValidationError
}

internal class Mack<out V : ValidationState> private constructor(
    private val data: ByteArray,
    val keySize: Int,
    val tagSize: Int,
) {
    private val bits = BitString.of(data)

    val tag0: BitString get() = bits.slice(0, tagSize)

    val macseq: Int get() = bits.load(tagSize, MACSEQ_BITS).toInt()

    val cop: Int get() = bits.load(tagSize + MACSEQ_BITS, COP_BITS).toInt()

    val numTags: Int get() = (8 * MACK_MESSAGE_BYTES - keySize) / (tagSize + TagAndInfo.TAG_INFO_BITS)

    fun key(): BitString {
        val start = (tagSize + TagAndInfo.TAG_INFO_BITS) * numTags
        return bits.slice(start, start + keySize)
    }

    fun tagAndInfo(n: Int): TagAndInfo<V> {
        require(n in 1 until numTags) { "tag index $n outside 1 until $numTags" }
        val size = tagSize + TagAndInfo.TAG_INFO_BITS
        return TagAndInfo(bits.slice(size * n, size * (n + 1)))
    }

    fun validate(key: Key<Validated>, prna: Svn, gstMack: Gst): Checked<Mack<Validated>, MackValidationError> {
        key.validateMacseq(this, prna, gstMack)?.let { return Checked.Failed(MackValidationError.MacseqError(it)) }
        for (index in 1 until numTags) {
            key.chain.validateAdkd(index, tagAndInfo(index), prna, gstMack)?.let {
                return Checked.Failed(MackValidationError.WrongAdkd(index, it))
            }
        }
        return Checked.Ok(Mack(data, keySize, tagSize))
    }

    override fun toString(): String = "Mack(tag0=$tag0, macseq=$macseq, cop=$cop, key=${key()})"

    companion object {
        const val MACSEQ_BITS = 12
        const val COP_BITS = 4

        fun notValidated(data: ByteArray, keySize: Int, tagSize: Int): Mack<NotValidated> {
            require(data.size == MACK_MESSAGE_BYTES)
            return Mack(data.copyOf(), keySize, tagSize)
        }
    }
}
