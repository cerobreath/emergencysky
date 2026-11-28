package ua.emergencysky.alerts.osnma

internal class StoredMack(val message: ByteArray, val nmaStatus: NmaStatus)

internal class MackStorage(private val storage: StorageSize = StorageSize.FULL) {
    private class Entry(val message: ByteArray, val svn: Svn, val nmaStatus: NmaStatus)

    private val macks = arrayOfNulls<Entry>(storage.mackDepth * storage.numSats)
    private val gsts = arrayOfNulls<Gst>(storage.mackDepth)
    private var writePointer = 0

    fun store(mack: ByteArray, svn: Svn, gst: Gst, nmaStatus: NmaStatus): Boolean {
        require(mack.size == MACK_MESSAGE_BYTES)
        adjustWritePointer(gst)
        val rowStart = writePointer * storage.numSats
        for (index in rowStart until rowStart + storage.numSats) {
            if (macks[index] == null) {
                macks[index] = Entry(mack.copyOf(), svn, nmaStatus)
                return true
            }
        }
        return false
    }

    private fun adjustWritePointer(gst: Gst) {
        val current = gsts[writePointer]
        if (current != null && current != gst) {
            writePointer = (writePointer + 1) % storage.mackDepth
            macks.fill(null, writePointer * storage.numSats, (writePointer + 1) * storage.numSats)
        }
        gsts[writePointer] = gst
    }

    fun get(svn: Svn, gst: Gst): StoredMack? {
        val row = gsts.indexOfFirst { it == gst }.takeIf { it >= 0 } ?: return null
        val rowStart = row * storage.numSats
        for (index in rowStart until rowStart + storage.numSats) {
            val entry = macks[index]
            if (entry != null && entry.svn == svn) return StoredMack(entry.message, entry.nmaStatus)
        }
        return null
    }
}
