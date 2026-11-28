package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OsnmaKeysTest {

    private fun dsmPkrForEmbeddedKey(): ByteArray {
        val blocks = 13
        val dsm = ByteArray(blocks * DSM_BLOCK_BYTES)
        dsm[0] = (((blocks - 6) shl 4) or OsnmaKeys.PUBLIC_KEY_MERKLE_LEAF_INDEX).toByte()
        OsnmaKeys.PUBLIC_KEY_MERKLE_SIBLINGS_HEX.forEachIndexed { level, node ->
            hex(node).copyInto(dsm, 1 + level * MERKLE_TREE_NODE_BYTES)
        }
        dsm[129] = ((OsnmaKeys.PUBLIC_KEY_NPKT_P256 shl 4) or OsnmaKeys.PUBLIC_KEY_ID).toByte()
        val key = hex(OsnmaKeys.PUBLIC_KEY_SEC1_HEX)
        key.copyInto(dsm, 130)
        val leaf = dsm.copyOfRange(129, 130 + key.size)
        val padding = Sha256.digest(OsnmaKeys.merkleTreeRoot(), leaf)
        padding.copyInto(dsm, 130 + key.size, 0, dsm.size - 130 - key.size)
        return dsm
    }

    @Test
    fun embeddedPublicKey2IsALeafOfTheEmbeddedMerkleTree() {
        val dsmPkr = DsmPkr(dsmPkrForEmbeddedKey())
        assertTrue(dsmPkr.checkPadding(OsnmaKeys.merkleTreeRoot()))
        val validated = MerkleTree(OsnmaKeys.merkleTreeRoot()).validatePkr(dsmPkr).okValue()
        assertEquals(OsnmaKeys.PUBLIC_KEY_ID, validated.id)
        assertArrayEquals(OsnmaKeys.publicKey().sec1, validated.sec1)
    }

    @Test
    fun anyTamperedBitBreaksTheEmbeddedProof() {
        val tree = MerkleTree(OsnmaKeys.merkleTreeRoot())
        for (byteIndex in listOf(1, 40, 100, 129, 140, 162)) {
            val dsm = dsmPkrForEmbeddedKey()
            dsm[byteIndex] = (dsm[byteIndex].toInt() xor 0x01).toByte()
            assertTrue("byte $byteIndex", tree.validatePkr(DsmPkr(dsm)) is Checked.Failed)
        }
    }

    @Test
    fun embeddedRootIsTheTopOfTheXmlTree() {
        val root = MerkleTree.rootFromLeaf(
            byteArrayOf(((OsnmaKeys.PUBLIC_KEY_NPKT_P256 shl 4) or OsnmaKeys.PUBLIC_KEY_ID).toByte()) +
                hex(OsnmaKeys.PUBLIC_KEY_SEC1_HEX),
            OsnmaKeys.PUBLIC_KEY_MERKLE_LEAF_INDEX,
            OsnmaKeys.PUBLIC_KEY_MERKLE_SIBLINGS_HEX.map { hex(it) },
        )
        assertArrayEquals(OsnmaKeys.merkleTreeRoot(), root)
        assertFalse(root.contentEquals(ByteArray(MERKLE_TREE_NODE_BYTES)))
    }

    @Test
    fun operationalOsnmaStartsEmpty() {
        val stats = operationalOsnma().stats
        assertEquals(null, stats.nmaStatus)
        assertFalse(stats.krootVerified)
        assertEquals(0, stats.tagsVerified)
        assertEquals(0, stats.tagsFailed)
    }
}
