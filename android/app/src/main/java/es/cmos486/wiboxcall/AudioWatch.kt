package es.cmos486.wiboxcall

/**
 * The silent-audio check: in a call with sound, the video plays but no audio byte has arrived after [GRACE_MILLIS].
 * Seen once on a first call over mobile data (video yes, door audio no; the next call was fine), cause not confirmed.
 * The call screen then starts the session again, once per call.
 */
object AudioWatch {
    const val GRACE_MILLIS = 6000L

    fun silent(stats: WebRtcSession.Stats, millisSinceConnected: Long): Boolean =
        millisSinceConnected >= GRACE_MILLIS && stats.videoFrames > 0 && stats.audioBytes <= 0
}
