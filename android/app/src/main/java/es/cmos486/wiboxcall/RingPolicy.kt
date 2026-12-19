package es.cmos486.wiboxcall

/**
 * Which WebRTC session the call screen may open, if any.
 *
 * With the wibox-media firmware a video viewer can hold the intercom's bus line (rtsp_intercom_line_enabled), which may
 * stop the indoor monitor from answering. So by default a ringing phone opens nothing: it shows the snapshot, and the
 * one call (video, door audio, microphone) starts when it is answered. With "Live video while ringing" on, it rings
 * with a video-only session and reconnects with audio on answer.
 */
object RingPolicy {
    enum class Session { NONE, VIDEO_ONLY, FULL }

    fun session(ringing: Boolean, liveRing: Boolean): Session = when {
        !ringing -> Session.FULL
        liveRing -> Session.VIDEO_ONLY
        else -> Session.NONE
    }
}
