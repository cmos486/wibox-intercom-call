package es.cmos486.wiboxcall

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import java.io.File

/** Plays a message preview (a WAV Home Assistant made) on this phone's speaker, as media. One at a time. */
object PreviewPlayer {
    private var player: MediaPlayer? = null

    fun play(context: Context, wav: ByteArray) {
        stop()
        val file = File(context.cacheDir, "preview.wav").apply { writeBytes(wav) }
        player = MediaPlayer().apply {
            setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            setDataSource(file.path)
            setOnCompletionListener { done -> done.release(); if (player === done) player = null }
            prepare()
            start()
        }
    }

    fun stop() {
        player?.release()
        player = null
    }
}
