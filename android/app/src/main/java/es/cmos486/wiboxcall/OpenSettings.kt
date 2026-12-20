package es.cmos486.wiboxcall

import android.content.Context

/** What the app shows when it is opened by hand (not by a ring). */
class OpenSettings(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("open", Context.MODE_PRIVATE)

    /** False (default): straight into the call, video and audio. True: the messages screen, no video. */
    var messagesScreen: Boolean
        get() = prefs.getBoolean("messages_screen", false)
        set(v) = prefs.edit().putBoolean("messages_screen", v).apply()
}
