package ua.emergencysky.alerts.osnma

import java.security.PublicKey

class OsnmaPublicKey private constructor(
    val id: Int,
    sec1: ByteArray,
    private val curve: EcdsaCurve,
    private val verifyingKey: PublicKey,
) {
    private val sec1Encoding = sec1.copyOf()

    val sec1: ByteArray get() = sec1Encoding.copyOf()

    internal val ecdsaFunction: EcdsaFunction
        get() = when (curve) {
            EcdsaCurve.P256 -> EcdsaFunction.P256_SHA256
            EcdsaCurve.P521 -> EcdsaFunction.P521_SHA512
        }

    internal fun verify(message: ByteArray, rawSignature: ByteArray): Boolean =
        curve.verify(verifyingKey, message, rawSignature)

    override fun toString(): String = "OsnmaPublicKey(id=$id, curve=$curve, sec1=${sec1Encoding.toHex()})"

    companion object {
        fun fromSec1(id: Int, sec1: ByteArray): OsnmaPublicKey {
            require(id in 0..15) { "OSNMA public key id $id outside 0..15" }
            val curve = EcdsaCurve.forSec1Length(sec1.size)
                ?: throw IllegalArgumentException("SEC1 point of ${sec1.size} bytes is neither P-256 nor P-521")
            return OsnmaPublicKey(id, sec1, curve, curve.toPublicKey(sec1))
        }
    }
}

internal enum class PkrError { RESERVED_FIELD, INVALID, NO_PUBLIC_KEY, NOT_ALERT, UNUSABLE_PUBLIC_KEY }

internal class MerkleTree(root: ByteArray) {
    private val root = root.copyOf()

    init {
        require(root.size == MERKLE_TREE_NODE_BYTES) { "Merkle tree root must be $MERKLE_TREE_NODE_BYTES bytes" }
    }

    fun validatePkr(dsmPkr: DsmPkr): Checked<OsnmaPublicKey, PkrError> {
        if (dsmPkr.newPublicKeyType !is NewPublicKeyType.EcdsaKey) return Checked.Failed(PkrError.NO_PUBLIC_KEY)
        validate(dsmPkr)?.let { return Checked.Failed(it) }
        return publicKeyFromPkr(dsmPkr)
    }

    fun validateAlertMessage(dsmPkr: DsmPkr): PkrError? {
        if (dsmPkr.newPublicKeyType != NewPublicKeyType.OsnmaAlertMessage) return PkrError.NO_PUBLIC_KEY
        return validate(dsmPkr)
    }

    private fun validate(dsmPkr: DsmPkr): PkrError? {
        val leaf = dsmPkr.merkleTreeLeaf() ?: return PkrError.RESERVED_FIELD
        return if (rootFromLeaf(leaf, dsmPkr.messageId, (0 until MERKLE_TREE_DEPTH).map { dsmPkr.intermediateTreeNode(it) })
                .contentEquals(root)
        ) {
            null
        } else {
            PkrError.INVALID
        }
    }

    companion object {
        const val MERKLE_TREE_DEPTH = 4

        fun rootFromLeaf(leaf: ByteArray, leafIndex: Int, siblings: List<ByteArray>): ByteArray {
            var index = leafIndex
            var node = Sha256.digest(leaf)
            for (sibling in siblings) {
                node = if (index and 1 == 0) Sha256.digest(node, sibling) else Sha256.digest(sibling, node)
                index = index ushr 1
            }
            return node
        }

        private fun publicKeyFromPkr(dsmPkr: DsmPkr): Checked<OsnmaPublicKey, PkrError> {
            val key = dsmPkr.newPublicKey() ?: return Checked.Failed(PkrError.RESERVED_FIELD)
            return try {
                Checked.Ok(OsnmaPublicKey.fromSec1(dsmPkr.newPublicKeyId, key))
            } catch (unusable: IllegalArgumentException) {
                Checked.Failed(PkrError.UNUSABLE_PUBLIC_KEY)
            } catch (unusable: java.security.GeneralSecurityException) {
                Checked.Failed(PkrError.UNUSABLE_PUBLIC_KEY)
            }
        }
    }
}
