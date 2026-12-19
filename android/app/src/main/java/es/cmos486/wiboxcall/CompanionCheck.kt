package es.cmos486.wiboxcall

import android.app.AppOpsManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings

/**
 * The ring opens this app through the Home Assistant app ("command_activity"). Android only lets an app start another
 * one from the background when it may "Display over other apps", which the person grants once, for the Home Assistant app.
 * Whether it has, can be read (best effort) from the app-ops of that app.
 */
object CompanionCheck {
    private val PACKAGES = listOf("io.homeassistant.companion.android", "io.homeassistant.companion.android.minimal")

    enum class State { ALLOWED, NOT_ALLOWED, UNKNOWN, NOT_INSTALLED }

    /** The installed Home Assistant app, if any. */
    fun companion(context: Context): String? = PACKAGES.firstOrNull { runCatching { context.packageManager.getApplicationInfo(it, 0) }.isSuccess }

    fun state(context: Context): State {
        val pkg = companion(context) ?: return State.NOT_INSTALLED
        return try {
            val uid = context.packageManager.getApplicationInfo(pkg, 0).uid
            val ops = context.getSystemService(AppOpsManager::class.java)
            val mode = if (android.os.Build.VERSION.SDK_INT >= 29) ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_SYSTEM_ALERT_WINDOW, uid, pkg)
                else @Suppress("DEPRECATION") ops.checkOpNoThrow(AppOpsManager.OPSTR_SYSTEM_ALERT_WINDOW, uid, pkg)
            when (mode) {
                AppOpsManager.MODE_ALLOWED -> State.ALLOWED
                AppOpsManager.MODE_ERRORED, AppOpsManager.MODE_IGNORED -> State.NOT_ALLOWED
                else -> State.UNKNOWN
            }
        } catch (e: Exception) {
            State.UNKNOWN
        }
    }

    /**
     * The system screen where the person allows it for the Home Assistant app: "Display over other apps" of that app,
     * or its app details where a phone has no such screen.
     */
    fun settingsIntent(context: Context): Intent {
        val pkg = companion(context) ?: return Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION)
        // Since Android 11 the overlay screen ignores "package:" for another app and shows the list of every app (seen
        // on a real phone): the Home Assistant app's details, where the permission is one tap away, are closer.
        if (android.os.Build.VERSION.SDK_INT >= 30) return Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$pkg"))
        val overlay = Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$pkg"))
        if (overlay.resolveActivity(context.packageManager) != null) return overlay
        return Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$pkg"))
    }
}
