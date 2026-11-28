package ua.emergencysky.alerts.osnma

private const val MAX_DSM_BLOCKS = 16
private const val MAX_DSM_BYTES = MAX_DSM_BLOCKS * DSM_BLOCK_BYTES

internal class Dsm(val id: Int, val dsmType: DsmType, val data: ByteArray)

internal class CollectDsm(private val recorder: OsnmaRecorder = OsnmaRecorder()) {
    private val dsm = ByteArray(MAX_DSM_BYTES)
    private val blockValid = BooleanArray(MAX_DSM_BLOCKS)
    internal var done = false
        private set
    private var dsmType: DsmType? = null
    private var dsmId = 0

    private fun reset() {
        blockValid.fill(false)
        done = false
    }

    fun feed(header: DsmHeader, block: ByteArray): Dsm? {
        require(block.size == DSM_BLOCK_BYTES)
        if (header.dsmId != dsmId || dsmType == null) {
            reset()
            dsmId = header.dsmId
            dsmType = header.dsmType
        }
        val type = dsmType!!
        if (done) return null
        storeBlock(header.dsmBlockId, block)
        val size = doneAndSize(type) ?: return null
        done = true
        return Dsm(dsmId, type, dsm.copyOf(size))
    }

    private fun storeBlock(blockId: Int, block: ByteArray) {
        val offset = blockId * DSM_BLOCK_BYTES
        if (blockValid[blockId]) {
            val stored = dsm.copyOfRange(offset, offset + DSM_BLOCK_BYTES)
            if (!stored.contentEquals(block)) {
                recorder.dsmBlockMismatches += 1
                recorder.error(
                    "DSM $dsmId block $blockId already stored, but its contents differ: " +
                        "stored = ${stored.toHex()}, just received = ${block.toHex()}",
                )
            }
        } else {
            block.copyInto(dsm, offset)
            blockValid[blockId] = true
        }
    }

    private fun doneAndSize(type: DsmType): Int? {
        if (!blockValid[0]) return null
        val nb = dsm.unsignedAt(0) ushr 4
        val blocks = numberOfBlocks(type, nb) ?: return null
        return if ((0 until blocks).all { blockValid[it] }) blocks * DSM_BLOCK_BYTES else null
    }

    private fun numberOfBlocks(type: DsmType, nb: Int): Int? {
        val blocks = when (type) {
            DsmType.PKR -> if (nb in 7..10) nb + 6 else null
            DsmType.KROOT -> if (nb in 1..8) nb + 6 else null
        }
        if (blocks == null) recorder.otherError("reserved NB value $nb for DSM type $type")
        return blocks
    }
}
