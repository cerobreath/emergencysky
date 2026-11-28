package ua.emergencysky.alerts.osnma

internal fun ByteArray.bitAt(index: Int): Boolean = (this[index ushr 3].toInt() shr (7 - (index and 7))) and 1 == 1

internal fun ByteArray.setBitAt(index: Int, value: Boolean) {
    val byteIndex = index ushr 3
    val mask = 1 shl (7 - (index and 7))
    val current = this[byteIndex].toInt()
    this[byteIndex] = (if (value) current or mask else current and mask.inv()).toByte()
}

internal fun ByteArray.loadBits(from: Int, length: Int): Long {
    require(length in 0..63)
    var value = 0L
    for (index in from until from + length) {
        value = (value shl 1) or (if (bitAt(index)) 1L else 0L)
    }
    return value
}

internal fun ByteArray.loadBitsAsInt(from: Int, length: Int): Int = loadBits(from, length).toInt()

internal fun ByteArray.storeBits(from: Int, length: Int, value: Long) {
    for (offset in 0 until length) {
        setBitAt(from + offset, (value shr (length - 1 - offset)) and 1L == 1L)
    }
}

internal fun ByteArray.unsignedAt(index: Int): Int = this[index].toInt() and 0xFF

internal fun ByteArray.toHex(): String {
    val digits = "0123456789abcdef"
    val text = StringBuilder(size * 2)
    for (byte in this) {
        val value = byte.toInt() and 0xFF
        text.append(digits[value ushr 4]).append(digits[value and 0x0F])
    }
    return text.toString()
}

internal fun hexToBytes(hex: String): ByteArray {
    val digits = hex.filterNot { it.isWhitespace() }
    require(digits.length % 2 == 0) { "hex string has an odd number of digits" }
    return ByteArray(digits.length / 2) { index ->
        val high = Character.digit(digits[2 * index], 16)
        val low = Character.digit(digits[2 * index + 1], 16)
        require(high >= 0 && low >= 0) { "invalid hex digit in $hex" }
        ((high shl 4) or low).toByte()
    }
}

internal class BitString private constructor(private val bytes: ByteArray, val size: Int) {

    operator fun get(index: Int): Boolean {
        require(index in 0 until size)
        return bytes.bitAt(index)
    }

    fun slice(from: Int, until: Int): BitString = of(bytes, from, until - from)

    fun load(from: Int = 0, length: Int = size): Long = bytes.loadBits(from, length)

    fun toByteArray(): ByteArray = bytes.copyOf()

    fun copyInto(destination: ByteArray, destinationBitOffset: Int) {
        for (index in 0 until size) {
            destination.setBitAt(destinationBitOffset + index, bytes.bitAt(index))
        }
    }

    fun isPrefixOf(candidate: ByteArray): Boolean {
        if (candidate.size * 8 < size) return false
        val wholeBytes = size / 8
        for (index in 0 until wholeBytes) {
            if (bytes[index] != candidate[index]) return false
        }
        for (index in wholeBytes * 8 until size) {
            if (bytes.bitAt(index) != candidate.bitAt(index)) return false
        }
        return true
    }

    operator fun plus(other: BitString): BitString {
        val joined = ByteArray((size + other.size + 7) / 8)
        copyInto(joined, 0)
        other.copyInto(joined, size)
        return BitString(joined, size + other.size)
    }

    override fun equals(other: Any?): Boolean =
        other is BitString && size == other.size && bytes.contentEquals(other.bytes)

    override fun hashCode(): Int = 31 * size + bytes.contentHashCode()

    override fun toString(): String = "BitString(size=$size, bits=${bytes.toHex()})"

    companion object {
        fun of(source: ByteArray, from: Int = 0, length: Int = source.size * 8 - from): BitString {
            require(from >= 0 && length >= 0 && from + length <= source.size * 8) {
                "bit range [$from, ${from + length}) outside ${source.size * 8} bits"
            }
            val extracted = ByteArray((length + 7) / 8)
            if (from % 8 == 0) {
                System.arraycopy(source, from / 8, extracted, 0, extracted.size)
                val trailingBits = extracted.size * 8 - length
                if (trailingBits > 0) {
                    val last = extracted.size - 1
                    extracted[last] = (extracted[last].toInt() and (0xFF shl trailingBits)).toByte()
                }
            } else {
                for (index in 0 until length) {
                    extracted.setBitAt(index, source.bitAt(from + index))
                }
            }
            return BitString(extracted, length)
        }
    }
}
