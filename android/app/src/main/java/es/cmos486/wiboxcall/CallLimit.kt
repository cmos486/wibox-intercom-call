package es.cmos486.wiboxcall

/**
 * How long a call may last, so a forgotten call does not hold the intercom bus: a warning WARN_SECONDS before the end,
 * then the call is hung up. The limit comes from Home Assistant ("maxCall" in the package).
 */
object CallLimit {
    const val WARN_SECONDS = 10
    const val DEFAULT_SECONDS = 180
    const val MIN_SECONDS = 30
    const val MAX_SECONDS = 600

    enum class State { RUNNING, WARNING, OVER }

    fun clamp(seconds: Int) = if (seconds <= 0) DEFAULT_SECONDS else seconds.coerceIn(MIN_SECONDS, MAX_SECONDS)

    fun state(elapsedSeconds: Long, limitSeconds: Int): State = when {
        elapsedSeconds >= limitSeconds -> State.OVER
        elapsedSeconds >= limitSeconds - WARN_SECONDS -> State.WARNING
        else -> State.RUNNING
    }

    fun left(elapsedSeconds: Long, limitSeconds: Int): Long = (limitSeconds - elapsedSeconds).coerceAtLeast(0)
}
