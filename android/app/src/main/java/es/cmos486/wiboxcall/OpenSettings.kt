package es.cmos486.wiboxcall

import android.content.Context

/** What the app shows when it is opened by hand (not by a ring). */
class OpenSettings(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("open", Context.MODE_PRIVATE)

    /** False (default): straight into the call, video and audio. True: the messages screen, no video. */
    var messagesScreen: Boolean
        get() = prefs.getBoolean("messages_screen", false)
        set(v) = prefs.edit().putBoolean("messages_screen", v).apply()

    /** How long a "hold to confirm" button must be held, in seconds (HoldTime.MIN..HoldTime.MAX). */
    var holdSeconds: Float
        get() = HoldTime.clamp(prefs.getFloat("hold_seconds", HoldTime.DEFAULT))
        set(v) = prefs.edit().putFloat("hold_seconds", HoldTime.clamp(v)).apply()
}

/** The rules of "hold to confirm", kept apart from the view so they can be tested. */
object HoldTime {
    const val MIN = 0.5f
    const val MAX = 2.0f
    const val DEFAULT = 1.0f
    const val STEP = 0.1f
    const val DEFAULT_MILLIS = 1000L

    /** Any value into the range, on a 0.1 s step; nonsense gives the default. */
    fun clamp(seconds: Float): Float {
        if (seconds.isNaN() || seconds.isInfinite()) return DEFAULT
        val c = seconds.coerceIn(MIN, MAX)
        return Math.round(c / STEP) * STEP
    }

    fun millis(seconds: Float): Long = Math.round(clamp(seconds) * 1000.0)

    /** Released before the end: not a confirmation, the button explains how to use it instead. */
    fun confirmed(heldMillis: Long, holdMillis: Long): Boolean = heldMillis >= holdMillis

    /** How long the fill takes to run back, from where the finger let go: quick, never instant. */
    fun unwindMillis(progress: Float): Long = (150 + 250 * progress.coerceIn(0f, 1f)).toLong()

    /** Settings slider position (0..15) and seconds. */
    fun fromStep(step: Int): Float = clamp(MIN + step * STEP)
    fun toStep(seconds: Float): Int = Math.round((clamp(seconds) - MIN) / STEP)
    val STEPS: Int get() = toStep(MAX)
}
