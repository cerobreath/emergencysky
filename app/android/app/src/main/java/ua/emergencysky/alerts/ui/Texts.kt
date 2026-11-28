package ua.emergencysky.alerts.ui

import java.util.Locale
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.roundToInt
import ua.emergencysky.alerts.geo.LatLon
import ua.emergencysky.alerts.integrity.Indicator
import ua.emergencysky.alerts.integrity.IntegrityState
import ua.emergencysky.alerts.integrity.OsnmaSummary
import ua.emergencysky.alerts.gnss.OsnmaPipeline
import ua.emergencysky.alerts.location.LocationNotice
import ua.emergencysky.alerts.location.LocationSource
import ua.emergencysky.alerts.zones.ClearReason
import ua.emergencysky.alerts.zones.EtaMinutes
import ua.emergencysky.alerts.zones.Sensitivity

object Texts {
    const val APP = "Emergency Sky"

    fun state(state: IntegrityState) = when (state) {
        IntegrityState.UNKNOWN -> "Немає даних GNSS"
        IntegrityState.OK -> "GNSS у нормі"
        IntegrityState.NO_FIX -> "Немає позиції GNSS"
        IntegrityState.JAMMED -> "GNSS заглушено"
        IntegrityState.SPOOFED -> "Підозра на підміну GNSS"
    }

    fun indicator(indicator: Indicator) = when (indicator) {
        Indicator.AGC_CN0_DROP -> "Підсилення приймача (AGC) і сигнали супутників впали разом"
        Indicator.AGC_BELOW_BASELINE -> "AGC набагато нижчий за звичний для цього телефона, сигналів майже немає"
        Indicator.CN0_RISE_AGC_DROP -> "Сигнали посилились, а AGC впав"
        Indicator.TIME_MISMATCH -> "Час GNSS розходиться з мережевим"
        Indicator.POSITION_JUMP -> "Позиція стрибнула з неможливою швидкістю"
        Indicator.NETWORK_MISMATCH -> "Позиція GNSS далеко від позиції за вишками і Wi-Fi"
        Indicator.MOCK_LOCATION -> "Позицію підставляє інший застосунок"
        Indicator.UNIFORM_CN0 -> "Усі супутники мають однакову силу сигналу"
        Indicator.STRONG_CN0 -> "Неприродно сильні сигнали, від 55 дБ·Гц"
        Indicator.OSNMA_TAG_FAILURE -> "Galileo OSNMA: криптопідписи навігаційних даних не сходяться"
    }

    fun source(source: LocationSource) = when (source) {
        LocationSource.GNSS -> "GNSS, перевірено"
        LocationSource.LAST_TRUSTED_FIX -> "остання перевірена позиція GNSS"
        LocationSource.MANUAL -> "обране вручну"
        LocationSource.NETWORK -> "Wi-Fi і вишки зв'язку"
        LocationSource.NONE -> "невідоме"
    }

    fun sensitivity(sensitivity: Sensitivity) = when (sensitivity) {
        Sensitivity.SENSITIVE -> "Чутливий, до 30 хв"
        Sensitivity.STANDARD -> "Стандарт, до 15 хв"
    }

    fun noticeTitle(notice: LocationNotice, state: IntegrityState) = when (notice) {
        LocationNotice.INTERFERENCE_PICK -> "${state(state)}: тривоги на паузі"
        LocationNotice.INTERFERENCE_USING_MANUAL -> "${state(state)}: тривоги за обраним місцем"
        LocationNotice.INTERFERENCE_USING_NETWORK -> "${state(state)}: тривоги за Wi-Fi і вишками"
        LocationNotice.NO_LOCATION -> "Місце невідоме: тривоги на паузі"
        LocationNotice.NONE -> ""
    }

    fun noticeBody(notice: LocationNotice) = when (notice) {
        LocationNotice.INTERFERENCE_PICK ->
            "Позиції телефона зараз не можна вірити. Обери приблизне місце на мапі, і тривоги повернуться."
        LocationNotice.INTERFERENCE_USING_MANUAL ->
            "Позицію GNSS не використовуємо. Якщо ти вже не там, обери нове місце."
        LocationNotice.INTERFERENCE_USING_NETWORK ->
            "Позицію GNSS не використовуємо. Місце визначено за мережами Wi-Fi і вишками зв'язку, глушіння й підміна супутників на нього не впливають."
        LocationNotice.NO_LOCATION -> "Обери приблизне місце на мапі, щоб отримувати тривоги."
        LocationNotice.NONE -> ""
    }

    fun eta(eta: EtaMinutes?) =
        if (eta == null) "≈? хв" else "≈${floor(eta.lower).toInt()}–${ceil(eta.upper).toInt()} хв"

    fun alarmTitle(threat: String, eta: EtaMinutes?) = "🔴 $threat у твій бік, ${eta(eta)}. В укриття."

    fun alarmBody(source: LocationSource) = "Місце: ${source(source)}"

    fun clearTitle(reason: ClearReason) = "✅ Відбій для твого місця: " + when (reason) {
        ClearReason.TRACK_ENDED -> "ціль втрачено або її відстеження завершено."
        ClearReason.LEFT_ZONE -> "розрахункова зона більше не охоплює твоє місце."
    }

    const val CLEAR_BODY = "Офіційну повітряну тривогу це не скасовує."

    fun osnma(pipeline: OsnmaPipeline?, summary: OsnmaSummary?, nowElapsedMs: Long): String? {
        if (pipeline == null || !pipeline.enabled) return null
        val prefix = "Galileo OSNMA: "
        val authenticated = summary?.authenticatedSvns.orEmpty()
        return prefix + when {
            pipeline.navigationMessagesSupported == false -> "телефон не віддає навігаційні повідомлення"
            authenticated.isNotEmpty() -> "автентифіковано " + authenticated.sorted().joinToString { "E%02d".format(Locale.ROOT, it) } +
                (summary?.lastVerifiedElapsedMs?.let { ", ${secondsAgo(nowElapsedMs - it)}" } ?: "")
            summary != null && summary.tagsVerified > 0 -> "підписи перевірялись ${summary.lastVerifiedElapsedMs?.let { secondsAgo(nowElapsedMs - it) } ?: ""}".trim()
            pipeline.pagesFed > 0 -> "збираємо ключі, сторінок I/NAV: ${pipeline.pagesFed}"
            pipeline.pagesWithoutCheckedTime > 0 -> "чекаємо перевіреного мережевого часу"
            else -> "чекаємо сторінок I/NAV від Galileo"
        } + (summary?.let { " · покриття за 30 хв ${it.coveragePercent}%" } ?: "")
    }

    private fun secondsAgo(ms: Long): String {
        val seconds = (ms / 1000).coerceAtLeast(0)
        return if (seconds < 120) "$seconds с тому" else "${seconds / 60} хв тому"
    }

    fun coordinates(position: LatLon) =
        String.format(Locale.ROOT, "%.4f, %.4f", position.latitude, position.longitude)

    fun accuracy(accuracyM: Double?): String = when {
        accuracyM == null -> ""
        accuracyM < 1_000 -> "±${accuracyM.roundToInt()} м"
        else -> String.format(Locale.ROOT, "±%.1f км", accuracyM / 1_000)
    }

    fun age(wallMs: Long?, nowMs: Long): String {
        if (wallMs == null) return ""
        val minutes = (nowMs - wallMs).coerceAtLeast(0) / 60_000
        return when {
            minutes < 1 -> "щойно"
            minutes < 60 -> "$minutes хв тому"
            minutes < 48 * 60 -> "${minutes / 60} год тому"
            else -> "${minutes / (24 * 60)} дн тому"
        }
    }
}
