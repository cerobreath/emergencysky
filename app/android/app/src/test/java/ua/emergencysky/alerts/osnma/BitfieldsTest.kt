package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BitfieldsTest {

    @Test
    fun nmaHeaderBroadcastOn20220307() {
        val nmaHeader = NmaHeader.notValidated(0x52)
        assertEquals(NmaStatus.TEST, nmaHeader.nmaStatus)
        assertEquals(1, nmaHeader.chainId)
        assertEquals(ChainAndPubkeyStatus.NOMINAL, nmaHeader.chainAndPubkeyStatus)
    }

    @Test
    fun dsmHeader() {
        val dsmHeader = DsmHeader(0x17)
        assertEquals(1, dsmHeader.dsmId)
        assertEquals(7, dsmHeader.dsmBlockId)
        assertEquals(DsmType.KROOT, dsmHeader.dsmType)
    }

    @Test
    fun dsmPkrBroadcastOn20231212And20231215() {
        val first = DsmPkr(hex(DSM_PKR_2023_12_12))
        assertEquals(13, first.numberOfBlocks())
        assertEquals(0, first.messageId)
        assertArrayEquals(
            hex("01 63 1b dc ed 79 d4 31 7b c2 87 0e e3 89 5b d5 9c f2 b6 ea 51 6f ab bf df 1d 73 96 26 14 6f fe"),
            first.intermediateTreeNode(0),
        )
        val itn1 = hex("31 6f a9 28 5f 5a 1e 44 04 24 13 bd af 18 aa 3c f6 84 72 33 97 d7 b8 32 5a ec a1 eb ca 9f 0f 64")
        val itn2 = hex("99 05 42 4c be 48 2a 1a 32 b0 10 64 f8 5d 0c 36 df 03 8e 52 ce 12 8e 7e c5 f3 23 e1 65 b1 82 a7")
        val itn3 = hex("15 37 bd b0 10 97 2e b4 a3 b9 0b aa cd 14 94 1e f4 0d a2 cb 2b 82 d3 78 b3 15 c0 08 de ce fd 8e")
        assertArrayEquals(itn1, first.intermediateTreeNode(1))
        assertArrayEquals(itn2, first.intermediateTreeNode(2))
        assertArrayEquals(itn3, first.intermediateTreeNode(3))
        assertEquals(NewPublicKeyType.EcdsaKey(EcdsaFunction.P256_SHA256), first.newPublicKeyType)
        assertEquals(1, first.newPublicKeyId)
        assertArrayEquals(
            hex("03 74 a9 25 cf a0 ff 18 05 e5 c5 a5 8f db a3 1b f0 14 5d 5b 5b e2 f0 62 d3 f8 bb 2e e9 8f 0f 6d b0"),
            first.newPublicKey(),
        )
        assertArrayEquals(hex("e8 23 c5 e7 5e 78"), first.padding())
        val merkleTreeRoot = hex("0E63F552C8021709043C239032EFFE941BF22C8389032F5F2701E0FBC80148B8")
        assertTrue(first.checkPadding(merkleTreeRoot))

        val second = DsmPkr(hex(DSM_PKR_2023_12_15))
        assertEquals(13, second.numberOfBlocks())
        assertEquals(1, second.messageId)
        assertArrayEquals(
            hex("e5 53 0a 33 d5 cb 60 c9 50 16 b8 ae c7 45 93 db cd f2 71 1d 39 9e a2 48 69 17 3c a2 29 37 9a 15"),
            second.intermediateTreeNode(0),
        )
        assertArrayEquals(itn1, second.intermediateTreeNode(1))
        assertArrayEquals(itn2, second.intermediateTreeNode(2))
        assertArrayEquals(itn3, second.intermediateTreeNode(3))
        assertEquals(NewPublicKeyType.EcdsaKey(EcdsaFunction.P256_SHA256), second.newPublicKeyType)
        assertEquals(2, second.newPublicKeyId)
        assertArrayEquals(
            hex("03 35 78 e5 c7 11 a9 c3 bd dd 1c a4 ee 85 f7 c5 1b 36 78 97 cb 40 b8 85 68 a0 c8 97 da 30 ef b7 c3"),
            second.newPublicKey(),
        )
        assertArrayEquals(hex("24 e0 22 2c 90 80"), second.padding())
        assertTrue(second.checkPadding(merkleTreeRoot))
    }

    @Test
    fun dsmKrootBroadcastOn20220307() {
        val dsm = DsmKroot(hex(DSM_KROOT_2022_03_07))
        assertEquals(8, dsm.numberOfBlocks())
        assertEquals(2, dsm.publicKeyId)
        assertEquals(1, dsm.krootChainId)
        assertEquals(HashFunctionField.SHA256, dsm.hashFunction)
        assertEquals(MacFunctionField.HMAC_SHA256, dsm.macFunction)
        assertEquals(128, dsm.keySize())
        assertEquals(40, dsm.tagSize())
        assertEquals(0x21, dsm.macLookupTable)
        assertEquals(0x498, dsm.krootWn)
        assertEquals(0x21, dsm.krootTowh)
        assertEquals(0x25d3964da3a2L, dsm.alpha)
        assertArrayEquals(hex("84 1e 1d e4 d4 58 c0 e9 84 24 76 e0 04 66 6c f3"), dsm.kroot())
        assertEquals(EcdsaFunction.P256_SHA256, dsm.ecdsaFunction())
        assertArrayEquals(
            hex(
                """79 58 de 28 51 97 a2 63 53 f1 a4 c6 6d 7e 3d 29
                   18 53 ba 5a 13 c9 c3 48 4a 26 77 70 11 2a 13 38
                   3e a5 2d 3a 01 9d 5b 6e 1d d1 87 b9 45 3c df 06
                   ca 7f 34 ea 14 97 52 5a af 18 f1 f9 f1 fc cb 12""",
            ),
            dsm.digitalSignature(),
        )
        assertArrayEquals(hex("29 89 77 35 c0 21 b0 41 73 93 b5"), dsm.padding())
        assertTrue(dsm.checkPadding(NmaHeader.notValidated(0x52)))
    }

    @Test
    fun mackBroadcastOn20220307() {
        val mack = Mack.notValidated(
            hex(
                """11 55 d3 71 f2 1f 30 a8 e4 ec e0 c0 1b 07 6d 17
                   7d 64 03 12 05 d4 02 7e 77 13 15 c0 4c ca 1c 16
                   99 1a 05 48 91 07 a7 f7 0e c5 42 b4 19 da 6a da
                   1c 0a 3d 6f 56 a5 e5 dc 59 a7 00 00""",
            ),
            keySize = 128,
            tagSize = 40,
        )
        assertEquals(128, mack.keySize)
        assertEquals(40, mack.tagSize)
        assertEquals(bits("11 55 d3 71 f2"), mack.tag0)
        assertEquals(0x1f3, mack.macseq)
        assertEquals(6, mack.numTags)
        assertEquals(bits("a8 e4 ec e0 c0"), mack.tagAndInfo(1).tag)
        assertEquals(Prnd.GalileoSvid(0x1b), mack.tagAndInfo(1).prnd)
        assertEquals(Adkd.INAV_CED, mack.tagAndInfo(1).adkd)
        assertEquals(bits("6d 17 7d 64 03"), mack.tagAndInfo(2).tag)
        assertEquals(Prnd.GalileoSvid(0x12), mack.tagAndInfo(2).prnd)
        assertEquals(Adkd.INAV_CED, mack.tagAndInfo(2).adkd)
        assertEquals(bits("d4 02 7e 77 13"), mack.tagAndInfo(3).tag)
        assertEquals(Prnd.GalileoSvid(0x15), mack.tagAndInfo(3).prnd)
        assertEquals(Adkd.SLOW_MAC, mack.tagAndInfo(3).adkd)
        assertEquals(bits("4c ca 1c 16 99"), mack.tagAndInfo(4).tag)
        assertEquals(Prnd.GalileoSvid(0x1a), mack.tagAndInfo(4).prnd)
        assertEquals(Adkd.INAV_CED, mack.tagAndInfo(4).adkd)
        assertEquals(bits("48 91 07 a7 f7"), mack.tagAndInfo(5).tag)
        assertEquals(Prnd.GalileoSvid(0x0e), mack.tagAndInfo(5).prnd)
        assertEquals(Adkd.SLOW_MAC, mack.tagAndInfo(5).adkd)
        assertEquals(bits("42 b4 19 da 6a da 1c 0a 3d 6f 56 a5 e5 dc 59 a7"), mack.key())
    }

    @Test
    fun malformedDsmKrootSizesAreRejectedInsteadOfCrashing() {
        val tooShortForAnySignature = hex(DSM_KROOT_2022_03_07).copyOf(7 * 13)
        tooShortForAnySignature[0] = 0x12
        val dsm = DsmKroot(tooShortForAnySignature)
        assertEquals(null, dsm.ecdsaFunction())
        assertEquals(false, dsm.checkPadding(NmaHeader.notValidated(0x52)))
    }

    companion object {
        const val DSM_PKR_2023_12_12 = """
            70 01 63 1b dc ed 79 d4 31 7b c2 87 0e e3 89 5b
            d5 9c f2 b6 ea 51 6f ab bf df 1d 73 96 26 14 6f
            fe 31 6f a9 28 5f 5a 1e 44 04 24 13 bd af 18 aa
            3c f6 84 72 33 97 d7 b8 32 5a ec a1 eb ca 9f 0f
            64 99 05 42 4c be 48 2a 1a 32 b0 10 64 f8 5d 0c
            36 df 03 8e 52 ce 12 8e 7e c5 f3 23 e1 65 b1 82
            a7 15 37 bd b0 10 97 2e b4 a3 b9 0b aa cd 14 94
            1e f4 0d a2 cb 2b 82 d3 78 b3 15 c0 08 de ce fd
            8e 11 03 74 a9 25 cf a0 ff 18 05 e5 c5 a5 8f db
            a3 1b f0 14 5d 5b 5b e2 f0 62 d3 f8 bb 2e e9 8f
            0f 6d b0 e8 23 c5 e7 5e 78"""

        const val DSM_PKR_2023_12_15 = """
            71 e5 53 0a 33 d5 cb 60 c9 50 16 b8 ae c7 45 93
            db cd f2 71 1d 39 9e a2 48 69 17 3c a2 29 37 9a
            15 31 6f a9 28 5f 5a 1e 44 04 24 13 bd af 18 aa
            3c f6 84 72 33 97 d7 b8 32 5a ec a1 eb ca 9f 0f
            64 99 05 42 4c be 48 2a 1a 32 b0 10 64 f8 5d 0c
            36 df 03 8e 52 ce 12 8e 7e c5 f3 23 e1 65 b1 82
            a7 15 37 bd b0 10 97 2e b4 a3 b9 0b aa cd 14 94
            1e f4 0d a2 cb 2b 82 d3 78 b3 15 c0 08 de ce fd
            8e 12 03 35 78 e5 c7 11 a9 c3 bd dd 1c a4 ee 85
            f7 c5 1b 36 78 97 cb 40 b8 85 68 a0 c8 97 da 30
            ef b7 c3 24 e0 22 2c 90 80"""

        const val DSM_KROOT_2022_03_07 = """
            22 50 49 21 04 98 21 25 d3 96 4d a3 a2 84 1e 1d
            e4 d4 58 c0 e9 84 24 76 e0 04 66 6c f3 79 58 de
            28 51 97 a2 63 53 f1 a4 c6 6d 7e 3d 29 18 53 ba
            5a 13 c9 c3 48 4a 26 77 70 11 2a 13 38 3e a5 2d
            3a 01 9d 5b 6e 1d d1 87 b9 45 3c df 06 ca 7f 34
            ea 14 97 52 5a af 18 f1 f9 f1 fc cb 12 29 89 77
            35 c0 21 b0 41 73 93 b5"""
    }
}
