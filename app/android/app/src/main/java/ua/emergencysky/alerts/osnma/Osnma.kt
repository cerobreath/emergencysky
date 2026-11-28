package ua.emergencysky.alerts.osnma

data class AuthenticatedData(
    val data: ByteArray,
    val gst: Gst,
    val authBits: Int,
    val svn: Int,
    val bitLength: Int,
) {
    override fun equals(other: Any?): Boolean =
        other is AuthenticatedData && data.contentEquals(other.data) && gst == other.gst &&
            authBits == other.authBits && svn == other.svn && bitLength == other.bitLength

    override fun hashCode(): Int = ((((data.contentHashCode() * 31) + gst.hashCode()) * 31 + authBits) * 31 + svn) * 31 + bitLength
}

data class OsnmaStats(
    val nmaStatus: String?,
    val krootVerified: Boolean,
    val teslaKeysVerified: Int,
    val teslaKeysFailed: Int,
    val tagsVerified: Int,
    val tagsFailed: Int,
    val macseqFailed: Int,
    val lastAuthenticatedGst: Gst?,
    val krootsVerified: Int = 0,
    val krootFailed: Int = 0,
    val adkdFailed: Int = 0,
    val staleTeslaKeys: Int = 0,
    val dummyTagsVerified: Int = 0,
    val dummyTagsFailed: Int = 0,
    val tagsFailedBySvn: Map<Int, Int> = emptyMap(),
    val publicKeysVerified: Int = 0,
    val merkleProofsFailed: Int = 0,
    val alertMessages: Int = 0,
    val dsmBlockMismatches: Int = 0,
    val otherErrors: Int = 0,
)

class Osnma private constructor(
    merkleTreeRoot: ByteArray?,
    publicKey: OsnmaPublicKey?,
    private val onlySlowMac: Boolean,
) {
    private val recorder = OsnmaRecorder()
    private val subframe = CollectSubframe()
    private val dsm = CollectDsm(recorder)
    private val navMessage = CollectNavMessage(StorageSize.FULL, recorder)
    private val mackStorage = MackStorage(StorageSize.FULL)
    private var merkleTree: MerkleTree? = merkleTreeRoot?.let { MerkleTree(it) }
    private val publicKeys = PublicKeyStore(publicKey, recorder)
    private val keys = KeyStore(recorder)

    @Synchronized
    fun feedInav(word: ByteArray, svn: Int, gst: Gst, band: InavBand) {
        require(word.size == INAV_WORD_BYTES) { "INAV word must be $INAV_WORD_BYTES bytes, got ${word.size}" }
        val satellite = Svn.of(svn) ?: return recorder.otherError("ignoring INAV word from invalid SVN $svn")
        navMessage.feed(word, satellite, gst, band)
    }

    @Synchronized
    fun feedOsnma(data: ByteArray, svn: Int, gst: Gst) {
        require(data.size == OSNMA_DATA_MESSAGE_BYTES) { "OSNMA field must be $OSNMA_DATA_MESSAGE_BYTES bytes, got ${data.size}" }
        if (data.all { it == 0.toByte() }) return
        val satellite = Svn.of(svn) ?: return recorder.otherError("ignoring OSNMA data from invalid SVN $svn")
        val completed = subframe.feed(data, satellite, gst) ?: return
        processSubframe(completed.hkroot, completed.mack, satellite, completed.gst)
    }

    @Synchronized
    fun cedAndStatus(svn: Int): AuthenticatedData? =
        Svn.of(svn)?.let { navMessage.cedAndStatus(it) }?.toAuthenticatedData()

    @Synchronized
    fun timingParameters(svn: Int): AuthenticatedData? =
        Svn.of(svn)?.let { navMessage.timingParameters(it) }?.toAuthenticatedData()

    @Synchronized
    fun timingParameters(): AuthenticatedData? = Svn.all
        .mapNotNull { navMessage.timingParameters(it) }
        .maxWithOrNull(compareBy<NavMessageData> { it.gst }.thenBy { it.authBits })
        ?.toAuthenticatedData()

    val stats: OsnmaStats
        @Synchronized get() = OsnmaStats(
            nmaStatus = recorder.latestNmaStatus?.label,
            krootVerified = recorder.krootVerified,
            teslaKeysVerified = recorder.teslaKeysVerified,
            teslaKeysFailed = recorder.teslaKeysFailed,
            tagsVerified = recorder.tagsVerified,
            tagsFailed = recorder.tagsFailed,
            macseqFailed = recorder.macseqFailed,
            lastAuthenticatedGst = navMessage.latestAuthenticatedGst(),
            krootsVerified = recorder.krootsVerified,
            krootFailed = recorder.krootFailed,
            adkdFailed = recorder.adkdFailed,
            staleTeslaKeys = recorder.staleTeslaKeys,
            dummyTagsVerified = recorder.dummyTagsVerified,
            dummyTagsFailed = recorder.dummyTagsFailed,
            tagsFailedBySvn = recorder.tagsFailedBySvn,
            publicKeysVerified = recorder.publicKeysVerified,
            merkleProofsFailed = recorder.merkleProofsFailed,
            alertMessages = recorder.alertMessages,
            dsmBlockMismatches = recorder.dsmBlockMismatches,
            otherErrors = recorder.otherErrors,
        )

    val events: List<String>
        @Synchronized get() = recorder.events

    private fun NavMessageData.toAuthenticatedData() =
        AuthenticatedData(data.toByteArray(), gst, authBits, svn.number, data.size)

    private fun processSubframe(hkroot: ByteArray, mack: ByteArray, svn: Svn, gst: Gst) {
        val nmaHeader = NmaHeader.notValidated(hkroot.unsignedAt(0))
        recorder.latestNmaStatus = nmaHeader.nmaStatus
        if (!mackStorage.store(mack, svn, gst, nmaHeader.nmaStatus)) {
            recorder.warn("no room to store MACK for $svn and $gst")
        }
        val dsmHeader = DsmHeader(hkroot.unsignedAt(1))
        dsm.feed(dsmHeader, hkroot.copyOfRange(2, HKROOT_MESSAGE_BYTES))?.let { processDsm(it, nmaHeader, gst) }
        validateMackKey(mack, gst)
    }

    private fun processDsm(dsm: Dsm, nmaHeader: NmaHeader<NotValidated>, gst: Gst) {
        when (dsm.dsmType) {
            DsmType.KROOT -> processDsmKroot(DsmKroot(dsm.data), nmaHeader, gst)
            DsmType.PKR -> processDsmPkr(DsmPkr(dsm.data))
        }
    }

    private fun processDsmKroot(dsmKroot: DsmKroot, nmaHeader: NmaHeader<NotValidated>, gst: Gst) {
        val pkid = dsmKroot.publicKeyId
        val publicKey = publicKeys.applicablePublicKey(pkid) ?: return
        when (val result = Key.fromDsmKroot(nmaHeader, dsmKroot, publicKey)) {
            is Checked.Ok -> {
                val (kroot, validatedHeader) = result.value
                recorder.krootVerified = true
                recorder.krootsVerified += 1
                recorder.info("verified KROOT with public key id $pkid at $gst, current NMA header: $validatedHeader")
                publicKeys.makePkidCurrent(pkid)
                keys.storeKroot(kroot, validatedHeader, gst)
                processNmaHeader(validatedHeader, pkid)
            }
            is Checked.Failed -> {
                recorder.krootFailed += 1
                recorder.error("could not verify KROOT at $gst: ${result.error}")
            }
        }
    }

    private fun processNmaHeader(nmaHeader: NmaHeader<Validated>, pkid: Int) {
        when (nmaHeader.nmaStatus) {
            NmaStatus.OPERATIONAL -> Unit
            NmaStatus.TEST -> Unit
            NmaStatus.RESERVED -> recorder.otherError("NMA status has a reserved value; assuming don't use")
            NmaStatus.DONT_USE -> {
                recorder.warn("NMA status is don't use")
                when (nmaHeader.chainAndPubkeyStatus) {
                    ChainAndPubkeyStatus.CHAIN_REVOKED -> keys.revoke(nmaHeader.chainId)
                    ChainAndPubkeyStatus.PUBLIC_KEY_REVOKED -> {
                        publicKeys.revoke(pkid)
                        keys.revoke(nmaHeader.chainId)
                    }
                    else -> Unit
                }
            }
        }
        val concernsCurrent = nmaHeader.nmaStatus != NmaStatus.OPERATIONAL && nmaHeader.nmaStatus != NmaStatus.TEST
        when (nmaHeader.chainAndPubkeyStatus) {
            ChainAndPubkeyStatus.RESERVED -> recorder.otherError("CPKS has a reserved value")
            ChainAndPubkeyStatus.NOMINAL -> Unit
            ChainAndPubkeyStatus.END_OF_CHAIN -> recorder.info("CPKS is end-of-chain")
            ChainAndPubkeyStatus.CHAIN_REVOKED -> recorder.warn(
                "CPKS is chain revoked: ${if (concernsCurrent) "current" else "previous"} chain has been revoked",
            )
            ChainAndPubkeyStatus.NEW_PUBLIC_KEY -> recorder.info("CPKS is new public key")
            ChainAndPubkeyStatus.PUBLIC_KEY_REVOKED -> recorder.warn(
                "CPKS is public key revoked: ${if (concernsCurrent) "current" else "past"} key has been revoked",
            )
            ChainAndPubkeyStatus.NEW_MERKLE_TREE -> recorder.warn("CPKS is new Merkle tree")
            ChainAndPubkeyStatus.ALERT_MESSAGE -> {
                recorder.warn("CPKS is alert message")
                alertMessageReceived()
            }
        }
    }

    private fun alertMessageReceived() {
        recorder.alertMessages += 1
        recorder.krootVerified = false
        recorder.warn("received OSNMA Alert Message; deleting all cryptographic material")
        merkleTree = null
        publicKeys.clear()
        keys.clear()
    }

    private fun processDsmPkr(dsmPkr: DsmPkr) {
        when (dsmPkr.newPublicKeyType) {
            is NewPublicKeyType.EcdsaKey -> processDsmPkrNewPublicKey(dsmPkr)
            NewPublicKeyType.OsnmaAlertMessage -> processDsmPkrAlertMessage(dsmPkr)
            NewPublicKeyType.Reserved -> recorder.otherError("reserved NPKT in DSM-PKR: $dsmPkr")
        }
    }

    private fun processDsmPkrNewPublicKey(dsmPkr: DsmPkr) {
        val tree = merkleTree
            ?: return recorder.otherError("could not verify public key because Merkle tree is not loaded")
        when (val result = tree.validatePkr(dsmPkr)) {
            is Checked.Ok -> {
                recorder.publicKeysVerified += 1
                recorder.info("verified public key in DSM-PKR: $dsmPkr")
                publicKeys.storeNewPublicKey(result.value)
            }
            is Checked.Failed -> {
                recorder.merkleProofsFailed += 1
                recorder.error("could not verify public key: ${result.error} in $dsmPkr")
            }
        }
    }

    private fun processDsmPkrAlertMessage(dsmPkr: DsmPkr) {
        val tree = merkleTree
            ?: return recorder.otherError("could not verify OSNMA Alert Message because Merkle tree is not loaded")
        when (val error = tree.validateAlertMessage(dsmPkr)) {
            null -> {
                recorder.warn("received valid OSNMA Alert Message in DSM-PKR: $dsmPkr")
                alertMessageReceived()
            }
            else -> {
                recorder.merkleProofsFailed += 1
                recorder.error("could not verify OSNMA Alert Message: $error")
            }
        }
    }

    private fun validateMackKey(mack: ByteArray, gst: Gst) {
        val currentKey = keys.currentKey() ?: return
        val chain = currentKey.chain
        val newKey = Key.fromBitString(Mack.notValidated(mack, chain.keySizeBits, chain.tagSizeBits).key(), gst, chain)
        val order = currentKey.gstSubframe.compareTo(newKey.gstSubframe)
        when {
            order == 0 -> Unit
            order > 0 -> {
                recorder.staleTeslaKeys += 1
                recorder.warn("got a key in MACK which is older than our current valid key: MACK key = $newKey, current valid key = $currentKey")
            }
            else -> when (val result = currentKey.validateKey(newKey)) {
                is Checked.Ok -> {
                    recorder.teslaKeysVerified += 1
                    keys.storeKey(result.value)
                    processTags(result.value)
                }
                is Checked.Failed -> {
                    recorder.teslaKeysFailed += 1
                    recorder.error("could not validate TESLA key $newKey using $currentKey: ${result.error}")
                }
            }
        }
    }

    private fun processTags(currentKey: Key<Validated>) {
        val gstMack = currentKey.gstSubframe.addSeconds(-Gst.SECONDS_PER_SUBFRAME)
        val gstSlowMac = gstMack.addSeconds(-SLOW_MAC_DELAY_SECONDS)
        val gstSlowMacKey = currentKey.gstSubframe.addSeconds(-SLOW_MAC_DELAY_SECONDS)
        val slowMacKey = keys.keyPastChain(gstSlowMacKey)?.let { chainKey ->
            val derivations = chainKey.gstSubframe.subframesDifference(gstSlowMacKey)
            if (derivations >= 0) chainKey.derive(derivations) else null
        }
        val chain = currentKey.chain
        for (svn in Svn.all) {
            if (!onlySlowMac) {
                mackStorage.get(svn, gstMack)?.let { stored ->
                    val mack = Mack.notValidated(stored.message, chain.keySizeBits, chain.tagSizeBits)
                    validateMack(mack, currentKey, svn, gstMack)?.let {
                        navMessage.processMack(it, currentKey, svn, gstMack, stored.nmaStatus)
                    }
                }
            }
            if (slowMacKey != null) {
                mackStorage.get(svn, gstSlowMac)?.let { stored ->
                    val mack = Mack.notValidated(stored.message, chain.keySizeBits, chain.tagSizeBits)
                    validateMack(mack, slowMacKey, svn, gstSlowMac)?.let {
                        navMessage.processMackSlowMac(it, currentKey, svn, gstSlowMac, stored.nmaStatus)
                    }
                }
            }
        }
    }

    private fun validateMack(mack: Mack<NotValidated>, key: Key<Validated>, prna: Svn, gstMack: Gst): Mack<Validated>? =
        when (val result = mack.validate(key, prna, gstMack)) {
            is Checked.Ok -> result.value
            is Checked.Failed -> {
                when (result.error) {
                    is MackValidationError.MacseqError -> recorder.macseqFailed += 1
                    is MackValidationError.WrongAdkd -> recorder.adkdFailed += 1
                }
                recorder.error("error validating $prna $gstMack MACK: ${result.error}")
                null
            }
        }

    companion object {
        private const val SLOW_MAC_DELAY_SECONDS = 300

        fun fromMerkleTree(merkleTreeRoot: ByteArray, publicKey: OsnmaPublicKey?, onlySlowMac: Boolean = false): Osnma {
            require(merkleTreeRoot.size == MERKLE_TREE_NODE_BYTES) { "Merkle tree root must be $MERKLE_TREE_NODE_BYTES bytes" }
            return Osnma(merkleTreeRoot, publicKey, onlySlowMac)
        }

        fun fromPublicKey(publicKey: OsnmaPublicKey, onlySlowMac: Boolean = false): Osnma =
            Osnma(null, publicKey, onlySlowMac)
    }
}

internal class PublicKeyStore(initial: OsnmaPublicKey?, private val recorder: OsnmaRecorder) {
    var current: OsnmaPublicKey? = initial
        private set
    var next: OsnmaPublicKey? = null
        private set

    fun clear() {
        current = null
        next = null
    }

    fun applicablePublicKey(pkid: Int): OsnmaPublicKey? {
        val currentKey = current
        val nextKey = next
        return when {
            currentKey != null && currentKey.id == pkid -> currentKey
            nextKey != null && nextKey.id == pkid -> nextKey.also {
                recorder.info("selecting next public key to authenticate KROOT")
            }
            currentKey != null -> null.also {
                recorder.otherError("could not verify KROOT because public key with id $pkid is not available")
            }
            else -> null.also { recorder.otherError("could not verify KROOT because no public key is available") }
        }
    }

    fun makePkidCurrent(pkid: Int) {
        if (current?.id == pkid) return
        val nextKey = next
        if (nextKey != null && nextKey.id == pkid) {
            current = nextKey
            next = null
        }
    }

    fun storeNewPublicKey(publicKey: OsnmaPublicKey) {
        val newPkid = publicKey.id
        val currentKey = current
        if (currentKey == null) {
            current = publicKey
            return
        }
        val currentPkid = currentKey.id
        if (newPkid < currentPkid) {
            recorder.otherError("received public key with id $newPkid smaller than current id $currentPkid; discarding")
            return
        }
        if (newPkid == currentPkid) return
        val nextKey = next
        if (nextKey == null) {
            next = publicKey
            return
        }
        val nextPkid = nextKey.id
        when {
            newPkid < nextPkid -> recorder.otherError(
                "received public key with id $newPkid smaller than the next id $nextPkid; discarding",
            )
            newPkid > nextPkid -> {
                recorder.warn("received public key with id $newPkid greater than the next id $nextPkid; overwriting")
                next = publicKey
            }
        }
    }

    fun revoke(newPkid: Int) {
        current?.takeIf { it.id < newPkid }?.let {
            recorder.warn("revoking public keys earlier than pkid $newPkid: revoking current public key $it")
            current = null
        }
        next?.takeIf { it.id < newPkid }?.let {
            recorder.warn("revoking public keys earlier than pkid $newPkid: revoking next public key $it")
            next = null
        }
        if (current == null && next != null) {
            current = next
            next = null
        }
    }
}

internal class KeyStore(private val recorder: OsnmaRecorder) {
    private class ChainInForce(val cid: Int, val startApplicability: Gst?)

    private val keys = arrayOfNulls<Key<Validated>>(2)
    private var chainInForce: ChainInForce? = null

    fun clear() {
        keys.fill(null)
        chainInForce = null
    }

    fun storeKroot(key: Key<Validated>, nmaHeader: NmaHeader<Validated>, gst: Gst) {
        val kid = key.chain.id
        val cid = nmaHeader.chainId
        val slot0 = keys[0]
        val slot1 = keys[1]
        when {
            slot0 != null && slot0.chain.id == kid -> Unit
            slot1 != null && slot1.chain.id == kid -> Unit
            slot0 == null -> keys[0] = key
            slot1 == null -> keys[1] = key
            slot0.chain.id == cid -> keys[1] = key
            else -> keys[0] = key
        }
        val previous = chainInForce
        chainInForce = ChainInForce(cid, if (previous != null && previous.cid != cid) gst else null)
    }

    fun storeKey(key: Key<Validated>) {
        val id = key.chain.id
        when {
            keys[0]?.chain?.id == id -> keys[0] = key
            keys[1]?.chain?.id == id -> keys[1] = key
        }
    }

    fun currentKey(): Key<Validated>? {
        val cid = chainInForce?.cid ?: return null
        return keys.firstOrNull { it != null && it.chain.id == cid }
    }

    fun keyPastChain(gst: Gst): Key<Validated>? {
        val inForce = chainInForce ?: return null
        val start = inForce.startApplicability
        return if (start != null && start > gst) {
            keys.firstOrNull { it != null && it.chain.id != inForce.cid }
        } else {
            currentKey()
        }
    }

    fun revoke(cid: Int) {
        for (index in keys.indices) {
            val key = keys[index]
            if (key != null && key.chain.id == cid) {
                recorder.warn("revoking TESLA key $key")
                keys[index] = null
            }
        }
    }
}
