package ua.emergencysky.alerts.osnma

data class GalileoInavPage(val word: ByteArray, val osnma: ByteArray, val evenOddValid: Boolean) {
    override fun equals(other: Any?): Boolean =
        other is GalileoInavPage && word.contentEquals(other.word) && osnma.contentEquals(other.osnma) &&
            evenOddValid == other.evenOddValid

    override fun hashCode(): Int = (word.contentHashCode() * 31 + osnma.contentHashCode()) * 31 + evenOddValid.hashCode()
}

internal object AndroidInavLayout {
    const val PAGE_PART_BITS = 114
    const val PACKED_BITS = 2 * PAGE_PART_BITS
    const val PACKED_BYTES = (PACKED_BITS + 7) / 8
    const val EVEN_FLAG_BIT = 0
    const val ODD_FLAG_BIT = PAGE_PART_BITS
    const val EVEN_DATA_FROM = 2
    const val EVEN_DATA_BITS = 112
    const val ODD_DATA_FROM = PAGE_PART_BITS + 2
    const val ODD_DATA_BITS = 16
    const val OSNMA_FROM = ODD_DATA_FROM + ODD_DATA_BITS
    const val OSNMA_BITS = 40
}

fun splitAndroidGalileoInav(data: ByteArray): GalileoInavPage? {
    if (data.size < AndroidInavLayout.PACKED_BYTES) return null
    val word = BitString.of(data, AndroidInavLayout.EVEN_DATA_FROM, AndroidInavLayout.EVEN_DATA_BITS) +
        BitString.of(data, AndroidInavLayout.ODD_DATA_FROM, AndroidInavLayout.ODD_DATA_BITS)
    val osnma = BitString.of(data, AndroidInavLayout.OSNMA_FROM, AndroidInavLayout.OSNMA_BITS)
    val evenOddValid = !data.bitAt(AndroidInavLayout.EVEN_FLAG_BIT) && data.bitAt(AndroidInavLayout.ODD_FLAG_BIT)
    return GalileoInavPage(word.toByteArray(), osnma.toByteArray(), evenOddValid)
}
