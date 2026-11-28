package ua.emergencysky.alerts.osnma

data class Gst(val wn: Int, val tow: Int) : Comparable<Gst> {
    init {
        require(wn >= 0) { "negative GST week number $wn" }
        require(tow in 0 until SECONDS_PER_WEEK) { "GST time of week $tow outside [0, $SECONDS_PER_WEEK)" }
    }

    fun addSeconds(seconds: Int): Gst {
        val weeks = seconds / SECONDS_PER_WEEK
        val remainder = seconds - weeks * SECONDS_PER_WEEK
        var newTow = tow + remainder
        var newWn = wn + weeks
        if (newTow < 0) {
            newWn -= 1
            newTow += SECONDS_PER_WEEK
        } else if (newTow >= SECONDS_PER_WEEK) {
            newWn += 1
            newTow -= SECONDS_PER_WEEK
        }
        return Gst(newWn, newTow)
    }

    fun addSubframes(subframes: Int): Gst = addSeconds(subframes * SECONDS_PER_SUBFRAME)

    fun subframeStart(): Gst = Gst(wn, tow / SECONDS_PER_SUBFRAME * SECONDS_PER_SUBFRAME)

    val isSubframeStart: Boolean get() = tow % SECONDS_PER_SUBFRAME == 0

    fun subframesDifference(other: Gst): Int =
        (wn - other.wn) * (SECONDS_PER_WEEK / SECONDS_PER_SUBFRAME) + (tow - other.tow) / SECONDS_PER_SUBFRAME

    override fun compareTo(other: Gst): Int = compareValuesBy(this, other, Gst::wn, Gst::tow)

    companion object {
        const val SECONDS_PER_WEEK = 604_800
        const val SECONDS_PER_SUBFRAME = 30

        fun fromSecondsSinceGstEpoch(seconds: Long): Gst {
            require(seconds >= 0) { "GST before the 1999-08-22 epoch" }
            return Gst((seconds / SECONDS_PER_WEEK).toInt(), (seconds % SECONDS_PER_WEEK).toInt())
        }
    }
}
