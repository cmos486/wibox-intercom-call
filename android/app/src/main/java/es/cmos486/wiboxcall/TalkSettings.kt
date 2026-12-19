package es.cmos486.wiboxcall

import android.content.Context

/** How talking to the door works. */
class TalkSettings(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("talk", Context.MODE_PRIVATE)

    /**
     * WebRTC's echo canceller (and the phone's own one, when it has it) on the microphone. On by default, as in the
     * browser card. Some phones turn the voice down with it; the door is also turned down while you talk.
     */
    var echoCancel: Boolean
        get() = prefs.getBoolean("echo_cancel", true)
        set(v) = prefs.edit().putBoolean("echo_cancel", v).apply()
}
