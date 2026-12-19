// SPDX-License-Identifier: Apache-2.0
// Ported from ks-reolink-doorbell-intercom (patrick11994), CallMode.java.
package es.cmos486.wiboxcall

import android.content.Context
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build

/**
 * Android's call mode for the length of a conversation. Most devices only cancel the echo of their own speaker while the
 * audio mode is MODE_IN_COMMUNICATION. Call mode would send the audio to the earpiece, so the loudspeaker is chosen
 * explicitly. Whatever was set before is put back afterwards.
 */
class CallMode(context: Context) {
    private val audio = context.applicationContext.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private var previousMode = -1
    private var previousSpeakerphone = false

    /** Enters call mode on the loudspeaker, once per call; returns what happened, for the log. */
    @Synchronized
    @Suppress("DEPRECATION")
    fun enter(): String? {
        if (previousMode >= 0) return null
        return try {
            previousMode = audio.mode
            audio.mode = AudioManager.MODE_IN_COMMUNICATION
            var route = "no loudspeaker"
            if (Build.VERSION.SDK_INT >= 31) {
                audio.availableCommunicationDevices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }?.let {
                    route = if (audio.setCommunicationDevice(it)) "loudspeaker" else "loudspeaker refused"
                }
            } else {
                previousSpeakerphone = audio.isSpeakerphoneOn
                audio.isSpeakerphoneOn = true
                route = "speakerphone"
            }
            "call mode " + (if (audio.mode == AudioManager.MODE_IN_COMMUNICATION) "on" else "refused") + ", " + route
        } catch (refused: RuntimeException) {
            "call mode: $refused"
        }
    }

    /** Leaves call mode and puts back the mode and route from before the call. */
    @Synchronized
    @Suppress("DEPRECATION")
    fun leave() {
        if (previousMode < 0) return
        try {
            if (Build.VERSION.SDK_INT >= 31) audio.clearCommunicationDevice() else audio.isSpeakerphoneOn = previousSpeakerphone
            audio.mode = previousMode
        } catch (ignored: RuntimeException) {
        }
        previousMode = -1
    }
}
