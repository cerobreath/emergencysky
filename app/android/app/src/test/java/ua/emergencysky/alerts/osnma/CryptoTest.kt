package ua.emergencysky.alerts.osnma

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.security.AlgorithmParameters
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.ECParameterSpec
import java.security.spec.ECPoint
import kotlin.random.Random

class CryptoTest {

    @Test
    fun sha3KnownAnswers() {
        assertEquals("a7ffc6f8bf1ed76651c14756a061d662f580ff4de43b49fa82d80a4b80f8434a", Sha3x256.digest(ByteArray(0)).toHex())
        assertEquals("3a985da74fe225b2045c172d6bd390bd855f086e3e9d525b46bfe24511431532", Sha3x256.digest("abc".toByteArray()).toHex())
    }

    @Test
    fun sha3MatchesTheJdkAcrossRateBoundaries() {
        val random = Random(20231007)
        val reference = MessageDigest.getInstance("SHA3-256")
        for (length in (0..300) + listOf(1000, 4096)) {
            val message = random.nextBytes(length)
            assertArrayEquals("length $length", reference.digest(message), Sha3x256.digest(message))
        }
    }

    @Test
    fun cmacAesRfc4493Vectors() {
        val key = hex("2b7e151628aed2a6abf7158809cf4f3c")
        val message = hex(
            "6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e5130c81c46a35ce411e5fbc1191a0a52eff69f2445df4f9b17ad2b417be66c3710",
        )
        assertEquals("bb1d6929e95937287fa37d129b756746", CmacAes128.mac(key, ByteArray(0)).toHex())
        assertEquals("070a16b46b4d4144f79bdd9dd04a287c", CmacAes128.mac(key, message.copyOf(16)).toHex())
        assertEquals("dfa66747de9ae63030ca32611497c827", CmacAes128.mac(key, message.copyOf(40)).toHex())
        assertEquals("51f0bebf7e3b9d92fc49741779363cfe", CmacAes128.mac(key, message).toHex())
    }

    @Test
    fun curveConstantsMatchTheJdkNamedCurves() {
        for ((curve, name) in listOf(EcdsaCurve.P256 to "secp256r1", EcdsaCurve.P521 to "secp521r1")) {
            val parameters = AlgorithmParameters.getInstance("EC")
            parameters.init(ECGenParameterSpec(name))
            val spec = parameters.getParameterSpec(ECParameterSpec::class.java)
            assertEquals(name, (spec.curve.field as java.security.spec.ECFieldFp).p, curve.prime)
            assertEquals(name, spec.curve.b, curve.coefficientB)
        }
    }

    @Test
    fun compressedAndUncompressedKeysVerifyRawSignaturesOnBothCurves() {
        for ((curve, name) in listOf(EcdsaCurve.P256 to "secp256r1", EcdsaCurve.P521 to "secp521r1")) {
            val generator = KeyPairGenerator.getInstance("EC")
            generator.initialize(ECGenParameterSpec(name))
            val pair = generator.generateKeyPair()
            val point = (pair.public as ECPublicKey).w
            val message = "OSNMA $name".toByteArray()
            val signer = Signature.getInstance(curve.signatureAlgorithm)
            signer.initSign(pair.private)
            signer.update(message)
            val raw = derToRaw(signer.sign(), curve.fieldBytes)

            for (sec1 in listOf(compressed(point, curve.fieldBytes), uncompressed(point, curve.fieldBytes))) {
                val key = OsnmaPublicKey.fromSec1(3, sec1)
                assertTrue(name, key.verify(message, raw))
                assertFalse(name, key.verify("tampered".toByteArray(), raw))
                assertArrayEquals(sec1, key.sec1)
            }
        }
    }

    @Test(expected = IllegalArgumentException::class)
    fun pointOffTheCurveIsRejected() {
        val sec1 = hex(OsnmaKeys.PUBLIC_KEY_SEC1_HEX)
        sec1[10] = (sec1[10].toInt() xor 1).toByte()
        val uncompressedOffCurve = byteArrayOf(4) + sec1.copyOfRange(1, 33) + sec1.copyOfRange(1, 33)
        OsnmaPublicKey.fromSec1(2, uncompressedOffCurve)
    }

    private fun fixedWidth(value: java.math.BigInteger, width: Int): ByteArray {
        val minimal = value.toByteArray().dropWhile { it == 0.toByte() }.toByteArray()
        return ByteArray(width - minimal.size) + minimal
    }

    private fun compressed(point: ECPoint, width: Int): ByteArray =
        byteArrayOf(if (point.affineY.testBit(0)) 3 else 2) + fixedWidth(point.affineX, width)

    private fun uncompressed(point: ECPoint, width: Int): ByteArray =
        byteArrayOf(4) + fixedWidth(point.affineX, width) + fixedWidth(point.affineY, width)

    private fun derToRaw(der: ByteArray, width: Int): ByteArray {
        var offset = 1
        offset += if (der[offset].toInt() and 0x80 != 0) 1 + (der[offset].toInt() and 0x7F) else 1
        val integers = mutableListOf<ByteArray>()
        repeat(2) {
            offset += 1
            val length = der[offset].toInt() and 0xFF
            offset += 1
            integers += der.copyOfRange(offset, offset + length)
            offset += length
        }
        return integers.flatMap { fixedWidth(java.math.BigInteger(1, it), width).toList() }.toByteArray()
    }
}
