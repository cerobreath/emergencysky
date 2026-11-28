package ua.emergencysky.alerts.osnma

internal fun hex(text: String): ByteArray = hexToBytes(text)

internal fun bits(text: String): BitString = BitString.of(hexToBytes(text))

internal fun svn(number: Int): Svn = Svn.of(number)!!

internal fun <T> Checked<T, *>.okValue(): T = when (this) {
    is Checked.Ok -> value
    is Checked.Failed -> throw AssertionError("expected success, got $error")
}

internal fun <E> Checked<*, E>.failure(): E = when (this) {
    is Checked.Ok -> throw AssertionError("expected failure, got $value")
    is Checked.Failed -> error
}
