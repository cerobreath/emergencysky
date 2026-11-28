package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TeslaTest {

    private fun chain2022() = Chain(
        id = 1,
        hashFunction = HashFunction.SHA256,
        macFunction = MacFunction.HMAC_SHA256,
        keySizeBytes = 16,
        tagSizeBits = 40,
        macLookupTable = 0x21,
        alpha = 0x25d3964da3a2L,
    )

    private fun chain2023() = Chain(
        id = 0,
        hashFunction = HashFunction.SHA256,
        macFunction = MacFunction.HMAC_SHA256,
        keySizeBytes = 16,
        tagSizeBits = 40,
        macLookupTable = 34,
        alpha = 0xe409305bb856L,
    )

    private fun mack2022(): Mack<NotValidated> = Mack.notValidated(
        hex(
            """7e ff 9e 16 a5 dd f0 04 f0 3c 9b 6b 1b 07 4d 49
               2e dd 67 0b 02 60 ef 9b 83 36 13 c0 94 a8 72 a7
               f6 12 05 8f 2e f7 63 24 0e c5 ca 40 0f ad f1 12
               47 9f 05 44 9a 25 d8 2e 80 c8 00 00""",
        ),
        keySize = 128,
        tagSize = 40,
    )

    private fun mack2023(): Mack<NotValidated> = Mack.notValidated(
        hex(
            """88 36 af a3 5b eb b1 32 bf 2f 08 e9 24 0f 0a d4
               c0 4f a2 08 0f 1d 02 fb 7f 53 03 c1 d4 a6 c5 3b
               4a 05 0f 82 b1 53 4c fe 08 cf b3 2c df 02 5f 50
               cf 39 04 d2 78 26 30 39 10 bf 00 00""",
        ),
        keySize = 128,
        tagSize = 40,
    )

    private fun key2022() =
        Key.fromSlice(hex("19 58 e7 76 6f b4 08 cb d6 a8 de fc e4 c7 d5 66"), Gst(1176, 121080), chain2022())

    private fun key2023() =
        Key.fromSlice(hex("33 4f d3 e5 68 c0 4e 2a 44 db a7 8a 03 01 c3 4a"), Gst(1268, 208920), chain2023())

    @Test
    fun oneWayFunction() {
        val chain = chain2022()
        val k0 = Key.fromSlice(hex("42 b4 19 da 6a da 1c 0a 3d 6f 56 a5 e5 dc 59 a7"), Gst(1176, 120930), chain)
        val k1 = Key.fromSlice(hex("95 42 aa d4 7a bf 39 ba fe 56 68 61 af e8 80 b2"), Gst(1176, 120960), chain)
        assertEquals(k0, k1.oneWayFunction())
    }

    @Test
    fun validationKroot() {
        val chain = chain2022()
        val kroot = Key.fromSlice(hex("84 1e 1d e4 d4 58 c0 e9 84 24 76 e0 04 66 6c f3"), Gst(1176, 0x21 * 3600 - 30), chain)
            .forceValid()
        val key = Key.fromSlice(hex("42 b4 19 da 6a da 1c 0a 3d 6f 56 a5 e5 dc 59 a7"), Gst(1176, 120930), chain)
        assertTrue(kroot.validateKey(key) is Checked.Ok)
    }

    @Test
    fun validationRejectsAKeyThatDoesNotChainBack() {
        val chain = chain2022()
        val kroot = Key.fromSlice(hex("84 1e 1d e4 d4 58 c0 e9 84 24 76 e0 04 66 6c f3"), Gst(1176, 0x21 * 3600 - 30), chain)
            .forceValid()
        val forged = Key.fromSlice(hex("42 b4 19 da 6a da 1c 0a 3d 6f 56 a5 e5 dc 59 a6"), Gst(1176, 120930), chain)
        assertEquals(KeyValidationError.WRONG_ONE_WAY_FUNCTION, kroot.validateKey(forged).failure())
        assertEquals(KeyValidationError.DOES_NOT_FOLLOW, kroot.validateKey(kroot).failure())
    }

    @Test
    fun tag0() {
        val tag0 = bits("8f 54 58 88 71")
        val key = key2022().forceValid()
        val navdataAdkd0 = BitString.of(
            hex(
                """12 07 d0 ec 19 90 2e 00 1f e1 06 aa 04 ed 97 12
                   11 f0 56 1f 49 ea ce 67 88 4d 18 57 81 9f 12 3f
                   f0 37 48 93 42 c3 c2 96 c7 65 c3 83 1a c4 85 40
                   01 7f fd 87 d0 fe 85 ee 31 ff f6 20 0c 68 0b fe
                   48 00 50 14 00""",
            ),
            0,
            549,
        )
        assertTrue(key.validateTag0(tag0, Gst(1176, 121050), svn(21), NmaStatus.TEST, navdataAdkd0))

        val flipped = navdataAdkd0.toByteArray().also { it[10] = (it[10].toInt() xor 0x04).toByte() }
        assertFalse(key.validateTag0(tag0, Gst(1176, 121050), svn(21), NmaStatus.TEST, BitString.of(flipped, 0, 549)))
    }

    @Test
    fun adkd() {
        val mack = mack2022()
        for (index in 1 until mack.numTags) {
            assertNull(chain2022().validateAdkd(index, mack.tagAndInfo(index), svn(19), Gst(1176, 121050)))
        }
    }

    @Test
    fun adkd2023WithFlexEntries() {
        val mack = mack2023()
        for (index in 1 until mack.numTags) {
            assertNull(chain2022().validateAdkd(index, mack.tagAndInfo(index), svn(3), Gst(1268, 208890)))
        }
    }

    @Test
    fun macseq() {
        assertNull(key2022().forceValid().validateMacseq(mack2022(), svn(19), Gst(1176, 121050)))
    }

    @Test
    fun macseq2023WithFlexEntries() {
        assertNull(key2023().forceValid().validateMacseq(mack2023(), svn(3), Gst(1268, 208890)))
    }

    @Test
    fun macseqFromAnotherSatelliteIsRejected() {
        assertEquals(
            MacseqCheckError.WrongMacseq,
            key2022().forceValid().validateMacseq(mack2022(), svn(20), Gst(1176, 121050)),
        )
    }

    @Test
    fun krootSignedByAnotherKeyIsRejected() {
        val wrongKey = OsnmaPublicKey.fromSec1(2, hex(OsnmaKeys.PUBLIC_KEY_SEC1_HEX))
        val result = Key.fromDsmKroot(
            NmaHeader.notValidated(0x52),
            DsmKroot(hex(BitfieldsTest.DSM_KROOT_2022_03_07)),
            wrongKey,
        )
        assertEquals(KrootValidationError.WrongEcdsa, result.failure())
    }
}
