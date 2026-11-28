package ua.emergencysky.alerts.osnma

import java.math.BigInteger
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.PublicKey
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

internal object Sha256 {
    fun digest(vararg parts: ByteArray): ByteArray {
        val digest = MessageDigest.getInstance("SHA-256")
        parts.forEach { digest.update(it) }
        return digest.digest()
    }
}

internal object Sha3x256 {
    private const val RATE_BYTES = 136
    private const val OUTPUT_BYTES = 32
    private const val ROUNDS = 24
    private const val DOMAIN_SEPARATION_PADDING = 0x06
    private const val FINAL_PADDING_BIT = 0x80

    private val roundConstants = longArrayOf(
        0x0000000000000001L, 0x0000000000008082L, 0x800000000000808AuL.toLong(), 0x8000000080008000uL.toLong(),
        0x000000000000808BL, 0x0000000080000001L, 0x8000000080008081uL.toLong(), 0x8000000000008009uL.toLong(),
        0x000000000000008AL, 0x0000000000000088L, 0x0000000080008009L, 0x000000008000000AL,
        0x000000008000808BL, 0x800000000000008BuL.toLong(), 0x8000000000008089uL.toLong(), 0x8000000000008003uL.toLong(),
        0x8000000000008002uL.toLong(), 0x8000000000000080uL.toLong(), 0x000000000000800AL, 0x800000008000000AuL.toLong(),
        0x8000000080008081uL.toLong(), 0x8000000000008080uL.toLong(), 0x0000000080000001L, 0x8000000080008008uL.toLong(),
    )

    private val rotationOffsets = intArrayOf(
        0, 1, 62, 28, 27,
        36, 44, 6, 55, 20,
        3, 10, 43, 25, 39,
        41, 45, 15, 21, 8,
        18, 2, 61, 56, 14,
    )

    fun digest(vararg parts: ByteArray): ByteArray {
        val message = concatenate(*parts)
        val paddedLength = (message.size / RATE_BYTES + 1) * RATE_BYTES
        val padded = message.copyOf(paddedLength)
        padded[message.size] = (padded[message.size].toInt() xor DOMAIN_SEPARATION_PADDING).toByte()
        padded[paddedLength - 1] = (padded[paddedLength - 1].toInt() xor FINAL_PADDING_BIT).toByte()

        val state = LongArray(25)
        for (blockStart in 0 until paddedLength step RATE_BYTES) {
            for (lane in 0 until RATE_BYTES / 8) {
                state[lane] = state[lane] xor littleEndianLong(padded, blockStart + 8 * lane)
            }
            permute(state)
        }
        val output = ByteArray(OUTPUT_BYTES)
        for (index in 0 until OUTPUT_BYTES) {
            output[index] = (state[index / 8] ushr (8 * (index % 8))).toByte()
        }
        return output
    }

    private fun littleEndianLong(bytes: ByteArray, offset: Int): Long {
        var value = 0L
        for (index in 7 downTo 0) {
            value = (value shl 8) or (bytes[offset + index].toLong() and 0xFF)
        }
        return value
    }

    private fun permute(state: LongArray) {
        val columnParity = LongArray(5)
        val rotated = LongArray(25)
        for (round in 0 until ROUNDS) {
            for (x in 0 until 5) {
                columnParity[x] = state[x] xor state[x + 5] xor state[x + 10] xor state[x + 15] xor state[x + 20]
            }
            for (x in 0 until 5) {
                val mix = columnParity[(x + 4) % 5] xor java.lang.Long.rotateLeft(columnParity[(x + 1) % 5], 1)
                for (y in 0 until 5) {
                    state[x + 5 * y] = state[x + 5 * y] xor mix
                }
            }
            for (x in 0 until 5) {
                for (y in 0 until 5) {
                    val target = y + 5 * ((2 * x + 3 * y) % 5)
                    rotated[target] = java.lang.Long.rotateLeft(state[x + 5 * y], rotationOffsets[x + 5 * y])
                }
            }
            for (y in 0 until 5) {
                for (x in 0 until 5) {
                    state[x + 5 * y] = rotated[x + 5 * y] xor
                        (rotated[(x + 1) % 5 + 5 * y].inv() and rotated[(x + 2) % 5 + 5 * y])
                }
            }
            state[0] = state[0] xor roundConstants[round]
        }
    }
}

internal object HmacSha256 {
    fun mac(key: ByteArray, message: ByteArray): ByteArray {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(key, "HmacSHA256"))
        return mac.doFinal(message)
    }
}

internal object CmacAes128 {
    const val KEY_BYTES = 16
    private const val BLOCK_BYTES = 16
    private const val SUBKEY_REDUCTION = 0x87

    @Suppress("GetInstance")
    fun mac(key: ByteArray, message: ByteArray): ByteArray {
        require(key.size == KEY_BYTES) { "CMAC-AES-128 needs a ${KEY_BYTES}-byte key, got ${key.size}" }
        val cipher = Cipher.getInstance("AES/ECB/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"))
        val firstSubkey = doubleInGaloisField(cipher.doFinal(ByteArray(BLOCK_BYTES)))
        val secondSubkey = doubleInGaloisField(firstSubkey)

        val blockCount = maxOf(1, (message.size + BLOCK_BYTES - 1) / BLOCK_BYTES)
        val lastBlockComplete = message.isNotEmpty() && message.size % BLOCK_BYTES == 0
        val lastBlockStart = (blockCount - 1) * BLOCK_BYTES
        val lastBlock = ByteArray(BLOCK_BYTES)
        val lastBlockLength = message.size - lastBlockStart
        System.arraycopy(message, lastBlockStart, lastBlock, 0, lastBlockLength)
        if (lastBlockComplete) {
            xorInPlace(lastBlock, firstSubkey)
        } else {
            lastBlock[lastBlockLength] = 0x80.toByte()
            xorInPlace(lastBlock, secondSubkey)
        }

        var chaining = ByteArray(BLOCK_BYTES)
        for (block in 0 until blockCount - 1) {
            val input = message.copyOfRange(block * BLOCK_BYTES, (block + 1) * BLOCK_BYTES)
            xorInPlace(input, chaining)
            chaining = cipher.doFinal(input)
        }
        xorInPlace(lastBlock, chaining)
        return cipher.doFinal(lastBlock)
    }

    private fun doubleInGaloisField(block: ByteArray): ByteArray {
        val doubled = ByteArray(BLOCK_BYTES)
        var carry = 0
        for (index in BLOCK_BYTES - 1 downTo 0) {
            val value = block[index].toInt() and 0xFF
            doubled[index] = ((value shl 1) or carry).toByte()
            carry = value ushr 7
        }
        if (carry == 1) {
            doubled[BLOCK_BYTES - 1] = (doubled[BLOCK_BYTES - 1].toInt() xor SUBKEY_REDUCTION).toByte()
        }
        return doubled
    }

    private fun xorInPlace(target: ByteArray, mask: ByteArray) {
        for (index in target.indices) {
            target[index] = (target[index].toInt() xor mask[index].toInt()).toByte()
        }
    }
}

internal enum class EcdsaCurve(
    val fieldBytes: Int,
    private val primeHex: String,
    private val coefficientBHex: String,
    private val subjectPublicKeyInfoPrefixHex: String,
    val signatureAlgorithm: String,
) {
    P256(
        fieldBytes = 32,
        primeHex = "FFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF",
        coefficientBHex = "5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B",
        subjectPublicKeyInfoPrefixHex = "3059301306072a8648ce3d020106082a8648ce3d030107034200",
        signatureAlgorithm = "SHA256withECDSA",
    ),
    P521(
        fieldBytes = 66,
        primeHex = "01FF" + "FF".repeat(64),
        coefficientBHex = "0051953EB9618E1C9A1F929A21A0B68540EEA2DA725B99B315F3B8B489918EF109E156193951EC7E937B1652C0BD3BB1BF073573DF883D2C34F1EF451FD46B503F00",
        subjectPublicKeyInfoPrefixHex = "30819b301006072a8648ce3d020106052b8104002303818600",
        signatureAlgorithm = "SHA512withECDSA",
    ),
    ;

    val prime: BigInteger by lazy { BigInteger(primeHex, 16) }
    val coefficientB: BigInteger by lazy { BigInteger(coefficientBHex, 16) }
    val signatureBytes: Int get() = 2 * fieldBytes
    private val coefficientA: BigInteger get() = prime.subtract(BigInteger.valueOf(3))

    fun toPublicKey(sec1: ByteArray): PublicKey {
        val uncompressed = uncompressedPoint(sec1)
        val subjectPublicKeyInfo = hexToBytes(subjectPublicKeyInfoPrefixHex) + uncompressed
        return KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(subjectPublicKeyInfo))
    }

    fun verify(publicKey: PublicKey, message: ByteArray, rawSignature: ByteArray): Boolean {
        if (rawSignature.size != signatureBytes) return false
        return try {
            val verifier = Signature.getInstance(signatureAlgorithm)
            verifier.initVerify(publicKey)
            verifier.update(message)
            verifier.verify(rawSignatureToDer(rawSignature))
        } catch (malformed: java.security.GeneralSecurityException) {
            false
        }
    }

    private fun uncompressedPoint(sec1: ByteArray): ByteArray {
        require(sec1.size == 1 + fieldBytes || sec1.size == 1 + 2 * fieldBytes) {
            "SEC1 point of ${sec1.size} bytes does not fit curve $name"
        }
        val prefix = sec1.unsignedAt(0)
        val x = BigInteger(1, sec1.copyOfRange(1, 1 + fieldBytes))
        val y = when {
            prefix == UNCOMPRESSED_PREFIX && sec1.size == 1 + 2 * fieldBytes ->
                BigInteger(1, sec1.copyOfRange(1 + fieldBytes, 1 + 2 * fieldBytes))
            (prefix == COMPRESSED_EVEN_PREFIX || prefix == COMPRESSED_ODD_PREFIX) && sec1.size == 1 + fieldBytes ->
                recoverY(x, wantOdd = prefix == COMPRESSED_ODD_PREFIX)
            else -> throw IllegalArgumentException("malformed SEC1 point for $name")
        }
        require(x < prime && y < prime && y.multiply(y).mod(prime) == curveRightHandSide(x)) {
            "SEC1 point is not on curve $name"
        }
        return byteArrayOf(UNCOMPRESSED_PREFIX.toByte()) + fixedWidth(x) + fixedWidth(y)
    }

    private fun curveRightHandSide(x: BigInteger): BigInteger =
        x.pow(3).add(coefficientA.multiply(x)).add(coefficientB).mod(prime)

    private fun recoverY(x: BigInteger, wantOdd: Boolean): BigInteger {
        val root = curveRightHandSide(x).modPow(prime.add(BigInteger.ONE).shiftRight(2), prime)
        return if (root.testBit(0) == wantOdd) root else prime.subtract(root).mod(prime)
    }

    private fun fixedWidth(value: BigInteger): ByteArray {
        val minimal = value.toByteArray().dropWhile { it == 0.toByte() }.toByteArray()
        require(minimal.size <= fieldBytes)
        return ByteArray(fieldBytes - minimal.size) + minimal
    }

    companion object {
        private const val UNCOMPRESSED_PREFIX = 0x04
        private const val COMPRESSED_EVEN_PREFIX = 0x02
        private const val COMPRESSED_ODD_PREFIX = 0x03

        fun forSec1Length(length: Int): EcdsaCurve? = entries.firstOrNull {
            length == 1 + it.fieldBytes || length == 1 + 2 * it.fieldBytes
        }
    }
}

internal fun rawSignatureToDer(rawSignature: ByteArray): ByteArray {
    val half = rawSignature.size / 2
    val r = derInteger(rawSignature.copyOfRange(0, half))
    val s = derInteger(rawSignature.copyOfRange(half, rawSignature.size))
    return byteArrayOf(DER_SEQUENCE_TAG) + derLength(r.size + s.size) + r + s
}

private const val DER_SEQUENCE_TAG: Byte = 0x30
private const val DER_INTEGER_TAG: Byte = 0x02

private fun derInteger(unsignedBigEndian: ByteArray): ByteArray {
    var magnitude = unsignedBigEndian.dropWhile { it == 0.toByte() }.toByteArray()
    if (magnitude.isEmpty() || magnitude[0].toInt() and 0x80 != 0) {
        magnitude = byteArrayOf(0) + magnitude
    }
    return byteArrayOf(DER_INTEGER_TAG) + derLength(magnitude.size) + magnitude
}

private fun derLength(length: Int): ByteArray = when {
    length < 0x80 -> byteArrayOf(length.toByte())
    length <= 0xFF -> byteArrayOf(0x81.toByte(), length.toByte())
    else -> byteArrayOf(0x82.toByte(), (length ushr 8).toByte(), length.toByte())
}

internal fun concatenate(vararg parts: ByteArray): ByteArray {
    val joined = ByteArray(parts.sumOf { it.size })
    var offset = 0
    for (part in parts) {
        System.arraycopy(part, 0, joined, offset, part.size)
        offset += part.size
    }
    return joined
}
