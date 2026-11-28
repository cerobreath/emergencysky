package ua.emergencysky.alerts.osnma

enum class InavBand { E1B, E5B }

internal const val HKROOT_SECTION_BYTES = 1
internal const val MACK_SECTION_BYTES = 4
internal const val OSNMA_DATA_MESSAGE_BYTES = HKROOT_SECTION_BYTES + MACK_SECTION_BYTES
internal const val WORDS_PER_SUBFRAME = 15
internal const val HKROOT_MESSAGE_BYTES = HKROOT_SECTION_BYTES * WORDS_PER_SUBFRAME
internal const val MACK_MESSAGE_BYTES = MACK_SECTION_BYTES * WORDS_PER_SUBFRAME
internal const val DSM_BLOCK_BYTES = 13
internal const val MERKLE_TREE_NODE_BYTES = 32
internal const val INAV_WORD_BYTES = 16
internal const val NUM_SVNS = 36

internal sealed interface ValidationState
internal object Validated : ValidationState
internal object NotValidated : ValidationState

internal sealed interface Checked<out T, out E> {
    data class Ok<out T>(val value: T) : Checked<T, Nothing>
    data class Failed<out E>(val error: E) : Checked<Nothing, E>
}

internal class StorageSize(val numSats: Int, val navMessageDepth: Int, val mackDepth: Int) {
    companion object {
        val FULL = StorageSize(numSats = 36, navMessageDepth = 13, mackDepth = 12)
        val SMALL = StorageSize(numSats = 12, navMessageDepth = 3, mackDepth = 2)
    }
}

@JvmInline
internal value class Svn private constructor(val number: Int) {
    override fun toString(): String = "E" + number.toString().padStart(2, '0')

    companion object {
        fun of(number: Int): Svn? = if (number in 1..NUM_SVNS) Svn(number) else null

        val all: List<Svn> = (1..NUM_SVNS).map { Svn(it) }
    }
}
