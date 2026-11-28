package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class MerkleTreeTest {

    private fun merkleTree2023() = MerkleTree(hex("0E63F552C8021709043C239032EFFE941BF22C8389032F5F2701E0FBC80148B8"))

    @Test
    fun message0BroadcastOn20231212() {
        val dsm = hex(BitfieldsTest.DSM_PKR_2023_12_12)
        val key = merkleTree2023().validatePkr(DsmPkr(dsm)).okValue()
        assertEquals(1, key.id)
        assertArrayEquals(hex("0374A925CFA0FF1805E5C5A58FDBA31BF0145D5B5BE2F062D3F8BB2EE98F0F6DB0"), key.sec1)
        dsm[40] = (dsm[40].toInt() xor 1).toByte()
        assertEquals(PkrError.INVALID, merkleTree2023().validatePkr(DsmPkr(dsm)).failure())
    }

    @Test
    fun message1BroadcastOn20231215() {
        val dsm = hex(BitfieldsTest.DSM_PKR_2023_12_15)
        assertEquals(2, merkleTree2023().validatePkr(DsmPkr(dsm)).okValue().id)
        dsm[123] = (dsm[123].toInt() xor 1).toByte()
        assertEquals(PkrError.INVALID, merkleTree2023().validatePkr(DsmPkr(dsm)).failure())
    }

    @Test
    fun pkrDeclaringP521KeyInThirteenBlocksIsRejectedInsteadOfCrashing() {
        val dsm = hex(BitfieldsTest.DSM_PKR_2023_12_12)
        dsm[129] = 0x31
        assertEquals(PkrError.RESERVED_FIELD, merkleTree2023().validatePkr(DsmPkr(dsm)).failure())
    }
}
