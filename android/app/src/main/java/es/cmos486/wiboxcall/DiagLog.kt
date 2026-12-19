package es.cmos486.wiboxcall

import android.content.Context
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * A small diagnostics log of the calls (connection steps, ICE state, tracks, incoming audio and video), kept in the
 * app's own storage and shared from Settings. No keys, addresses or tokens are written: only states and counters.
 */
object DiagLog {
    private const val FILE = "diagnostics.log"
    private const val MAX_BYTES = 128 * 1024
    private val time = SimpleDateFormat("MM-dd HH:mm:ss", Locale.ROOT)

    @Synchronized
    fun log(context: Context, line: String) {
        val file = File(context.applicationContext.filesDir, FILE)
        runCatching {
            if (file.length() > MAX_BYTES) file.writeText(file.readText().takeLast(MAX_BYTES / 2).substringAfter('\n'))
            file.appendText("${time.format(Date())} $line\n")
        }
    }

    @Synchronized
    fun text(context: Context): String = runCatching { File(context.applicationContext.filesDir, FILE).readText() }.getOrDefault("")

    /** The lines of the last [minutes] minutes (lines start with "MM-dd HH:mm:ss"). */
    fun recent(context: Context, minutes: Int, now: java.util.Calendar = java.util.Calendar.getInstance()): String {
        val from = (now.clone() as java.util.Calendar).apply { add(java.util.Calendar.MINUTE, -minutes) }
        val cut = java.text.SimpleDateFormat("MM-dd HH:mm:ss", java.util.Locale.US).format(from.time)
        return text(context).lineSequence().filter { it.length >= 14 && it.substring(0, 14) >= cut }.joinToString("\n")
    }

    @Synchronized
    fun clear(context: Context) { File(context.applicationContext.filesDir, FILE).delete() }
}
