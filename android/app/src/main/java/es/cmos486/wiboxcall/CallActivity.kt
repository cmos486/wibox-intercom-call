package es.cmos486.wiboxcall

import android.Manifest
import android.app.Activity
import android.graphics.Color
import android.graphics.Outline
import android.media.AudioManager
import android.os.Bundle
import android.os.SystemClock
import android.util.Log
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.ViewOutlineProvider
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import io.getstream.webrtc.android.ui.VideoTextureViewRenderer
import org.webrtc.RendererCommon

/**
 * The call screen. Opened by a ring (sealed package from Home Assistant), it rings over the lock screen with the
 * snapshot and, as soon as it connects, the live video in the round badge. Answering stops the ring and reconnects
 * the WebRTC call with the door's sound and the microphone (push-to-talk). Opened from the launcher it shows the
 * live video of the last intercom used. Logs go to logcat under "WiboxCall".
 */
class CallActivity : Activity() {
    private companion object {
        const val TAG = "WiboxCall"
        const val RETRY_SECONDS = 5
        const val NETWORK_GRACE_MILLIS = 20_000L  // a call without network for this long is hung up
        const val MAX_QUIET_RETRIES = 5  // reconnect attempts before the "camera disconnected" screen is shown
        const val SLIDE_LOCK_DP = 72  // how far up the talk button is slid to lock the microphone on
        const val TALKING_DUCK = 0.3  // the door's loudness while the microphone is open
        const val ANSWER_POLL_MILLIS = 2000L  // how often a ringing phone asks whether the ring was answered elsewhere
        const val DESCRIPTION_POLL_MILLIS = 3000L  // during the answered call, how often it asks for a late description
        const val DESCRIPTION_WAIT_MILLIS = 170_000L  // ...and for how long after the ring (Home Assistant keeps a ring 180 s)
        const val RING_FRESH_SECONDS = 90  // a ring older than this, tapped late, just opens the call
        const val SNAPSHOT_TRIES = 6
        const val SIGNATURE_MARGIN_SECONDS = 20  // a signed address this close to its end is renewed before use
    }

    private var t0 = SystemClock.elapsedRealtime()
    private var session: WebRtcSession? = null
    private var sessionGen = 0
    private var sessionAudio = false  // the current session carries sound and microphone (answered), not only video
    private var connected = false
    private var failures = 0
    private var rtc: WebRtcConfig? = null  // the signalling address in use (from the package, or renewed)
    private var needFresh = false  // the last attempt failed: ask Home Assistant for a new signed address first
    private lateinit var title: TextView
    private lateinit var descView: TextView  // the ring's description on the call screen, when it came
    private lateinit var controls: LinearLayout
    private lateinit var callRoot: LinearLayout
    private lateinit var headerView: View
    private lateinit var topRow: View
    private lateinit var ringOverlay: RingOverlay
    private lateinit var actionsRow: LinearLayout
    private lateinit var doorSlot: FrameLayout  // the fixed "Open door" button on the call screen
    private lateinit var quickRow: QuickRow
    private var hasQuick = false
    private lateinit var emptyView: LinearLayout
    private lateinit var emptyImage: ImageView
    private lateinit var emptyText: TextView
    private lateinit var emptyButton: Button
    private lateinit var emptyChoices: LinearLayout
    private var currentConfig: CameraConfig? = null
    private var lastRefresh = -10_000L
    private var homeConfig: CameraConfig? = null  // the main screen (messages, no video) is shown for it
    private lateinit var strip: LinearLayout
    private lateinit var signal: SignalBars
    private lateinit var micIcon: ImageView
    private var micPulse: android.animation.ObjectAnimator? = null
    private var roundTrip = -1
    private var connectedAt = 0L  // when the current session connected (elapsedRealtime)
    private var audioRetried = false  // the silent-audio retry is done at most once per call
    private var statsTicks = 0
    private lateinit var diagText: TextView
    private var intentArrivedMs = 0L
    private var lostBannerShown = false
    private var disconnected = false
    private var callMode: CallMode? = null
    private lateinit var talkButton: Button
    private var pressed = false
    private var locked = false
    private lateinit var timer: TextView
    private var callStart = 0L
    private val tick = object : Runnable {
        override fun run() {
            if (callStart > 0) {
                val sec = (SystemClock.elapsedRealtime() - callStart) / 1000
                timer.text = "%d:%02d".format(sec / 60, sec % 60)
                timer.visibility = View.VISIBLE
            } else {
                timer.visibility = View.GONE
            }
            checkLimit()
            timer.postDelayed(this, 1000)
        }
    }

    private fun startTimer() { lostBannerShown = false; if (callStart == 0L) { callStart = SystemClock.elapsedRealtime(); limitFrom = callStart; kept = false; tick.run() } }

    // --- The call's length limit, and the ways a call ends without the person: so the intercom bus is never held ---

    private var limitFrom = 0L        // when the limit's count started: the call's start, or the "keep going"
    private var kept = false          // "keep going" was used (once per call)
    private var ended = false         // the call was hung up by the app: nothing reconnects by itself
    private var endedInBackground = false  // ended because the screen left: it comes back when the screen does
    private lateinit var limitBar: LinearLayout
    private lateinit var limitText: TextView
    private lateinit var keepButton: Button

    private fun checkLimit() {
        val config = currentConfig
        if (callStart == 0L || config == null || ringing || ended) { limitBar.visibility = View.GONE; return }
        val elapsed = (SystemClock.elapsedRealtime() - limitFrom) / 1000
        when (CallLimit.state(elapsed, config.maxCall)) {
            CallLimit.State.RUNNING -> limitBar.visibility = View.GONE
            CallLimit.State.WARNING -> {
                limitText.text = getString(R.string.limit_warning, CallLimit.left(elapsed, config.maxCall).toInt())
                keepButton.visibility = if (kept) View.GONE else View.VISIBLE
                limitBar.visibility = View.VISIBLE
            }
            CallLimit.State.OVER -> endCall(getString(R.string.ended_limit, config.maxCall / 60, config.maxCall % 60), "time limit ${config.maxCall}s")
        }
    }

    private fun keepGoing() {
        if (kept) return
        kept = true
        limitFrom = SystemClock.elapsedRealtime()
        limitBar.visibility = View.GONE
        mark("keep going: limit counted again")
    }

    /** The app hangs up: the WebRTC session (socket and peer connection) is closed, and nothing reconnects by itself. */
    private fun endCall(message: String, why: String) {
        if (ended) return
        mark("call ended by the app: $why")
        val config = currentConfig
        sessionGen++
        closeSession()
        window.decorView.removeCallbacks(networkGrace)
        emptyButton.removeCallbacks(countdown)
        callMode?.leave(); callMode = null
        pressed = false; locked = false
        callStart = 0L; firstFrame = false
        roundTrip = -1
        ended = true
        disconnected = false
        limitBar.visibility = View.GONE
        showEmpty(R.drawable.art_disconnected_anim, message, getString(R.string.reconnect)) { reconnect() }
        if (config != null) title.text = config.name
    }

    private fun reconnect() {
        ended = false
        endedInBackground = false
        if (currentConfig == null) { connect(); return }
        if (callMode == null && !ringing) enterCallAudio()
        retry()
    }

    /** The network went away during a call: if it is not back within NETWORK_GRACE_MILLIS, the call is hung up. */
    private val networkGrace = Runnable {
        if (!networkUp() && currentConfig != null && !ringing && !ended) endCall(getString(R.string.ended_network), "no network for ${NETWORK_GRACE_MILLIS / 1000}s")
    }
    private var lastUp = 0L
    private var speaker = true
    private lateinit var speakerButton: ImageButton

    /** Loudspeaker or earpiece; the call mode itself stays on. */
    private fun setSpeaker(on: Boolean) {
        speaker = on
        val audio = getSystemService(AUDIO_SERVICE) as AudioManager
        if (android.os.Build.VERSION.SDK_INT >= 31) {
            val type = if (on) android.media.AudioDeviceInfo.TYPE_BUILTIN_SPEAKER else android.media.AudioDeviceInfo.TYPE_BUILTIN_EARPIECE
            audio.availableCommunicationDevices.firstOrNull { it.type == type }?.let { audio.setCommunicationDevice(it) }
        } else {
            @Suppress("DEPRECATION") audio.isSpeakerphoneOn = on
        }
        speakerButton.setImageResource(if (on) R.drawable.ic_speaker else R.drawable.ic_earpiece)
        speakerButton.contentDescription = getString(if (on) R.string.speaker else R.string.earpiece)
    }

    /** Grey while connecting, green when talking is possible, red while the microphone is sending. */
    private enum class Mic { OFF, CONNECTING, ON }

    private fun micAllowed() = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == android.content.pm.PackageManager.PERMISSION_GRANTED
    private fun talkReady() = connected && sessionAudio && session?.hasMic == true

    /** The status strip: signal bars from the round trip, and the microphone's three looks. */
    private fun updateStrip() {
        signal.level = if (roundTrip < 0) null else SignalBars.levelFor(roundTrip)
        val state = when {
            !micAllowed() || (connected && sessionAudio && session?.hasMic != true) -> Mic.OFF
            talkReady() -> Mic.ON
            else -> Mic.CONNECTING
        }
        micIcon.setImageResource(when (state) { Mic.ON -> R.drawable.ic_mic_on; Mic.CONNECTING -> R.drawable.ic_mic_connecting; Mic.OFF -> R.drawable.ic_mic_off })
        micIcon.contentDescription = getString(when (state) { Mic.ON -> R.string.mic_connected; Mic.CONNECTING -> R.string.mic_connecting; Mic.OFF -> R.string.mic_disconnected })
        micPulse?.cancel()
        micIcon.alpha = 1f
        if (state == Mic.CONNECTING) {
            micPulse = android.animation.ObjectAnimator.ofFloat(micIcon, View.ALPHA, 1f, 0.25f).apply {
                duration = 600; repeatCount = android.animation.ValueAnimator.INFINITE; repeatMode = android.animation.ValueAnimator.REVERSE; start()
            }
        }
    }

    /** A tap on the microphone icon fixes what it can: ask for the permission. */
    private fun onMicIconClicked() {
        if (!micAllowed()) requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 1)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val micNow = permissions.indexOf(Manifest.permission.RECORD_AUDIO).let { it >= 0 && grantResults.getOrNull(it) == android.content.pm.PackageManager.PERMISSION_GRANTED }
        // The microphone can only join a call in its first offer: an answered call without it is started again.
        if (micNow && sessionAudio && session?.hasMic != true) currentConfig?.let { restartSession(it, true) }
        updateStrip()
    }

    /** The talk button always says the same; it is grey until the call can carry the microphone. */
    private fun updateButton() {
        val ready = talkReady()
        talkButton.isEnabled = ready
        val fill = if (pressed || locked) Ui.RED else if (ready) Ui.GREEN else Ui.SURFACE2
        talkButton.background = Ui.surface(this, fill, 32)
        talkButton.setTextColor(if (ready || pressed || locked) Color.WHITE else Ui.MUTED)
        talkButton.setCompoundDrawablesWithIntrinsicBounds(R.drawable.ic_mic_white, 0, 0, 0)
        talkButton.compoundDrawableTintList = android.content.res.ColorStateList.valueOf(if (ready || pressed || locked) Color.WHITE else Ui.MUTED)
        talkButton.text = when {
            locked -> getString(R.string.talking_locked)
            pressed -> getString(R.string.talking_slide)
            else -> getString(R.string.hold_to_talk)
        }
        val talking = pressed || locked
        session?.setMicEnabled(talking)
        // While the microphone is open the door is turned down, so the phone's speaker is not heard again by its microphone (echo).
        session?.setRemoteVolume(if (talking) TALKING_DUCK else 1.0)
        updateStrip()
    }

    private lateinit var videoFrame: FrameLayout
    private lateinit var videoView: VideoTextureViewRenderer
    private lateinit var snapshotView: ImageView
    private var videoW = 0
    private var videoH = 0
    private var firstFrame = false

    /** Largest picture of the video's own shape that fits the free space; while ringing, the round badge. */
    private fun fitVideo() {
        if (videoFrame.width == 0) return
        val w: Int
        val h: Int
        if (ringing) {
            h = dp(RingOverlay.BADGE_DP)
            w = if (videoW > 0 && videoH > 0) h * videoW / videoH else h
        } else if (videoW > 0 && videoH > 0) {
            val scale = minOf(videoFrame.width.toFloat() / videoW, videoFrame.height.toFloat() / videoH)
            w = (videoW * scale).toInt(); h = (videoH * scale).toInt()
        } else {
            w = MATCH_PARENT; h = MATCH_PARENT
        }
        val lp = videoView.layoutParams
        if (lp.width != w || lp.height != h) { lp.width = w; lp.height = h; videoView.layoutParams = lp }
        syncSnapshot()
    }

    /** The snapshot sits exactly where the video is (also as the round badge) until the first frame arrives. */
    private fun syncSnapshot() {
        val v = videoView.layoutParams
        val s = snapshotView.layoutParams
        if (s.width != v.width || s.height != v.height) { s.width = v.width; s.height = v.height; snapshotView.layoutParams = s }
        snapshotView.translationX = videoView.translationX
        snapshotView.translationY = videoView.translationY
        snapshotView.outlineProvider = videoView.outlineProvider
        snapshotView.clipToOutline = videoView.clipToOutline
    }

    private fun mark(what: String) {
        Log.i(TAG, "$what at ${SystemClock.elapsedRealtime() - t0} ms")
        DiagLog.log(this, "$what at ${SystemClock.elapsedRealtime() - t0} ms")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // A ring must reach the person even when the phone is locked: show over the lock screen and wake the display.
        // Only this screen does so; settings and pairing stay behind the lock.
        if (android.os.Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(android.view.WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or android.view.WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON)
        }
        history = RingHistory(java.io.File(filesDir, "rings"))
        // A TextureView renderer: it can be clipped to a circle and moved, for the camera badge while ringing.
        videoView = VideoTextureViewRenderer(this).apply {
            init(WebRtcSession.egl.eglBaseContext, object : RendererCommon.RendererEvents {
                override fun onFirstFrameRendered() = runOnUiThread { onFirstFrame() }
                override fun onFrameResolutionChanged(width: Int, height: Int, rotation: Int) = runOnUiThread {
                    val turned = rotation % 180 != 0
                    videoW = if (turned) height else width; videoH = if (turned) width else height
                    fitVideo()
                }
            })
            setScalingType(RendererCommon.ScalingType.SCALE_ASPECT_FIT)
        }
        snapshotView = ImageView(this).apply { scaleType = ImageView.ScaleType.CENTER_CROP; visibility = View.GONE }
        talkButton = Button(this).apply {
            isAllCaps = false
            textSize = 17f
            typeface = android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL)
            stateListAnimator = null
            compoundDrawablePadding = dp(10)
            setPadding(dp(20), 0, dp(20), 0)
        }
        speakerButton = Ui.iconButton(this, R.drawable.ic_speaker, getString(R.string.speaker), 56) { }
        val closeButton = Ui.iconButton(this, R.drawable.ic_close, getString(R.string.close), 56, 0x33E5484D) { finish() }
        timer = Ui.text(this, "", 16f, Ui.MUTED)
        title = Ui.text(this, getString(R.string.doorbell_default), 24f, bold = true)

        val settingsButton = Ui.iconButton(this, R.drawable.ic_settings, getString(R.string.settings), 44, 0x00000000) {
            startActivity(android.content.Intent(this, SettingsActivity::class.java))
        }
        val header = Ui.header(this, getString(R.string.app_name), settingsButton, null)
        headerView = header

        val titleLine = LinearLayout(this).apply {
            gravity = Gravity.BOTTOM
            addView(title, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            addView(timer, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        }
        descView = Ui.text(this, "", 15f, Ui.MUTED).apply {
            visibility = View.GONE
            maxLines = 3
            ellipsize = android.text.TextUtils.TruncateAt.END
            setPadding(0, dp(4), 0, 0)
        }
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(4), dp(20), dp(10))
            addView(titleLine, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(descView, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }
        topRow = top
        val frame = FrameLayout(this)
        frame.addView(videoView, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER))
        frame.addView(snapshotView, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER))
        // Diagnostics over the video, shown and hidden with a long press on the call's timer.
        diagText = TextView(this).apply {
            textSize = 11f
            typeface = android.graphics.Typeface.MONOSPACE
            setTextColor(0xFFFFFFFF.toInt())
            setBackgroundColor(0xAA000000.toInt())
            setPadding(dp(8), dp(6), dp(8), dp(6))
            visibility = View.GONE
        }
        frame.addView(diagText, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.TOP))
        // "The call ends in 10 s", with one "keep going".
        limitText = Ui.text(this, "", 15f, 0xFF1A1300.toInt(), bold = true)
        keepButton = Ui.button(this, getString(R.string.keep_going), Ui.Kind.TONAL, 44) { keepGoing() }
        limitBar = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            background = Ui.shape(this@CallActivity, Ui.AMBER, 16)
            setPadding(dp(16), dp(8), dp(8), dp(8))
            addView(limitText, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            addView(keepButton, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
            visibility = View.GONE
        }
        frame.addView(limitBar, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.BOTTOM).apply { setMargins(dp(12), 0, dp(12), dp(12)) })
        timer.setOnLongClickListener { diagText.visibility = if (diagText.visibility == View.VISIBLE) View.GONE else View.VISIBLE; true }
        videoFrame = frame
        emptyImage = ImageView(this)
        emptyText = Ui.text(this, "", 18f, 0xCCFFFFFF.toInt()).apply { gravity = Gravity.CENTER; setPadding(dp(32), dp(20), dp(32), dp(20)) }
        emptyButton = Ui.button(this, "", Ui.Kind.PRIMARY) { }
        emptyChoices = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        emptyView = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            visibility = View.GONE
            setBackgroundColor(Ui.BG)  // covers the last video frame, which the surface keeps
            addView(emptyImage, LinearLayout.LayoutParams(dp(200), dp(200)))
            addView(emptyText, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(emptyChoices, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { setMargins(dp(32), 0, dp(32), dp(12)) })
            addView(emptyButton, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        }
        signal = SignalBars(this)
        micIcon = ImageView(this).apply { setOnClickListener { onMicIconClicked() } }
        strip = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.BOTTOM
            visibility = View.GONE
            addView(signal, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { bottomMargin = dp(6) })
            addView(micIcon, LinearLayout.LayoutParams(dp(22), dp(22)).apply { marginStart = dp(10); bottomMargin = dp(4) })
        }
        (timer.parent as LinearLayout).addView(strip, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(14) })
        frame.addView(emptyView, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER))

        quickRow = QuickRow(this)
        doorSlot = FrameLayout(this)
        actionsRow = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            setPadding(dp(16), dp(10), dp(16), 0)
            addView(doorSlot, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(quickRow, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) })
        }
        controls = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(12), dp(16), dp(16))
            addView(speakerButton, LinearLayout.LayoutParams(dp(56), dp(56)))
            addView(talkButton, LinearLayout.LayoutParams(0, dp(64), 1f).apply { setMargins(dp(12), 0, dp(12), 0) })
            addView(closeButton, LinearLayout.LayoutParams(dp(56), dp(56)))
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Ui.BG)
            addView(header, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(top, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(frame, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
            addView(actionsRow, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(controls, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            Ui.fitSystemBars(this)
        }
        callRoot = root
        ringOverlay = RingOverlay(this).apply {
            visibility = View.GONE
            onAnswer = { answer() }
            onDeny = { deny() }
            onQuickOpened = { ringPlayer?.stop() }  // the person is looking at the options: stop the noise
        }
        // The ring screen sits under the call screen: while ringing, the call screen is empty but for the live video, which
        // is moved over the ring screen's badge.
        setContentView(FrameLayout(this).apply {
            setBackgroundColor(Ui.BG)
            addView(ringOverlay, MATCH_PARENT, MATCH_PARENT)
            addView(root, MATCH_PARENT, MATCH_PARENT)
            addView(ringOverlay.popup, MATCH_PARENT, MATCH_PARENT)
        })
        frame.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> fitVideo(); if (ringing) positionBadge() }
        logIntent(intent)
        volumeControlStream = AudioManager.STREAM_VOICE_CALL
        updateButton()
        tick.run()
        (getSystemService(CONNECTIVITY_SERVICE) as android.net.ConnectivityManager).registerDefaultNetworkCallback(networkCallback)
        requestPermissions(if (android.os.Build.VERSION.SDK_INT >= 33) arrayOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS) else arrayOf(Manifest.permission.RECORD_AUDIO), 1)
        InfoActivity.checkInBackground(this)

        // Hold to talk. Slide up while holding, or press twice quickly, to lock the microphone on; a press ends the lock.
        var downY = 0f
        talkButton.setOnTouchListener { _, e ->
            when (e.action) {
                MotionEvent.ACTION_MOVE -> if (pressed && !locked) {
                    val up = (downY - e.rawY).coerceAtLeast(0f)
                    talkButton.translationY = -minOf(up, Ui.dp(this, SLIDE_LOCK_DP).toFloat())
                    if (up >= Ui.dp(this, SLIDE_LOCK_DP)) {
                        locked = true
                        talkButton.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                        talkButton.animate().translationY(0f).setDuration(160).start()
                        updateButton()
                    }
                }
                MotionEvent.ACTION_DOWN -> if (talkButton.isEnabled) {
                    downY = e.rawY
                    if (locked) {
                        locked = false; pressed = false
                    } else {
                        locked = SystemClock.elapsedRealtime() - lastUp < 350
                        pressed = true; mark("talk pressed")
                    }
                    talkButton.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS); updateButton()
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (pressed) {
                    talkButton.animate().translationY(0f).setDuration(160).start()
                    pressed = false; lastUp = SystemClock.elapsedRealtime()
                    updateButton()
                } else lastUp = 0
            }
            true
        }
        speakerButton.setOnClickListener { setSpeaker(!speaker) }
        window.decorView.post { connect() }
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()

    /** The screen's three states: a call (video and controls), no intercom yet, or the camera is out of reach. */
    private fun showCall() {
        disconnected = false
        emptyButton.removeCallbacks(countdown)
        (emptyImage.drawable as? android.graphics.drawable.Animatable)?.stop()
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        emptyView.visibility = View.GONE
        controls.visibility = if (ringing) View.GONE else View.VISIBLE
        strip.visibility = View.VISIBLE
        updateStrip()
    }

    private fun showEmpty(art: Int, message: String, action: String, onAction: () -> Unit) {
        emptyImage.setImageResource(art)
        emptyImage.visibility = View.VISIBLE
        (emptyImage.drawable as? android.graphics.drawable.Animatable)?.start()
        emptyText.text = message
        emptyChoices.removeAllViews()
        emptyButton.text = action
        emptyButton.setOnClickListener { onAction() }
        window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        emptyView.visibility = View.VISIBLE
        controls.visibility = View.GONE
        strip.visibility = View.GONE
        timer.visibility = View.GONE
        title.text = if (disconnected) title.text else getString(R.string.doorbell_default)
    }

    private fun showNoCamera(message: String) =
        showEmpty(R.drawable.art_no_camera_anim, message, getString(R.string.pair_phone)) { startActivity(android.content.Intent(this, PairActivity::class.java)) }

    /** The intercom that was in use is gone and several remain: the person picks one. */
    private fun showChooser(cameras: List<CameraConfig>) {
        showEmpty(R.drawable.art_no_camera_anim, getString(R.string.choose_camera), getString(R.string.pair_phone)) { startActivity(android.content.Intent(this, PairActivity::class.java)) }
        for (camera in cameras) {
            emptyChoices.addView(Ui.button(this, camera.name, Ui.Kind.TONAL) {
                startActivity(android.content.Intent(this, CallActivity::class.java).putExtra(Doorbell.EXTRA_DOORBELL, camera.id).addFlags(android.content.Intent.FLAG_ACTIVITY_SINGLE_TOP))
            }, Ui.lp(context = this, bottom = 8))
        }
    }

    private fun showDisconnected(reason: String, banner: String) {
        if (ringing) { lostWhileRinging = true; return }  // the ring goes on (with the snapshot); the call is retried on answer
        closeSession()
        disconnected = true
        if (!lostBannerShown) { lostBannerShown = true; Banner.show(this, banner) }
        showEmpty(R.drawable.art_disconnected_anim, reason, getString(R.string.try_again)) { retry() }
        startCountdown()
    }

    /** Try again now, with a new signed address. */
    private fun retry() {
        emptyButton.removeCallbacks(countdown)
        failures = 0
        needFresh = true
        val config = currentConfig ?: return connect()
        showCall()
        startAllowedSession(config)
    }

    /** "Try again (5)": the button counts down and presses itself, and starts over if the camera is still out of reach. */
    private val countdown = object : Runnable {
        var left = RETRY_SECONDS

        override fun run() {
            if (!disconnected) return
            if (left <= 0) { retry(); return }
            emptyButton.text = "${getString(R.string.try_again)} ($left)"
            left--
            emptyButton.postDelayed(this, 1000)
        }
    }

    private fun startCountdown() {
        emptyButton.removeCallbacks(countdown)
        countdown.left = RETRY_SECONDS
        emptyButton.post(countdown)
    }

    private fun networkUp(): Boolean {
        val cm = getSystemService(CONNECTIVITY_SERVICE) as android.net.ConnectivityManager
        return cm.getNetworkCapabilities(cm.activeNetwork)?.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
    }

    private val networkCallback = object : android.net.ConnectivityManager.NetworkCallback() {
        override fun onLost(network: android.net.Network) {
            runOnUiThread { window.decorView.removeCallbacks(networkGrace); window.decorView.postDelayed(networkGrace, NETWORK_GRACE_MILLIS) }
        }

        override fun onAvailable(network: android.net.Network) {
            // The network is back (or changed, Wi-Fi to mobile): try the call again by itself, unless the app hung up.
            runOnUiThread {
                window.decorView.removeCallbacks(networkGrace)
                if (ended) return@runOnUiThread
                val config = currentConfig
                // Not while it rings with the snapshot only: no stream may open before the answer.
                if (config != null && RingPolicy.session(ringing, config.liveRing) == RingPolicy.Session.NONE) return@runOnUiThread
                if (disconnected || (config != null && session == null)) retry()
            }
        }
    }

    // --- Ringing: the app was opened by a ring, so it rings (sound, vibration) until answered, denied or timed out ---

    private var ringing = false
    private lateinit var history: RingHistory
    private var ringEntryId = 0L
    private var ringPictureTaken = false
    private var ringPlayer: RingPlayer? = null
    private var lostWhileRinging = false
    private var lastRungIntent: android.content.Intent? = null
    private val ringTimeout = Runnable { if (ringing) endRing(RingHistory.MISSED) }
    private var ringConfig: CameraConfig? = null

    /** While it rings, ask Home Assistant every couple of seconds whether the ring was answered elsewhere or is over. */
    private val pollAnswered: Runnable = Runnable {
        val config = ringConfig
        if (!ringing || config == null || config.ringId.isEmpty()) return@Runnable
        Thread {
            val poll = QuickClient.ringState(config)
            runOnUiThread {
                poll?.description?.let { showDescription(it) }
                if (!ringing) return@runOnUiThread
                when (poll?.state) {
                    "answered" -> endRing(RingHistory.ANSWERED)  // somebody else (or the handset, or the door) has it
                    "missed" -> endRing(RingHistory.MISSED)  // the intercom gave up
                    else -> window.decorView.postDelayed(pollAnswered, ANSWER_POLL_MILLIS)
                }
            }
        }.start()
    }

    private var description = ""
    private var ringStartedAt = 0L

    /** The ring's description (from Home Assistant): under the name while it rings, under the title in the call, and in the history. */
    private fun showDescription(text: String) {
        if (text == description) return
        description = text
        ringOverlay.setDescription(text)
        descView.text = text
        descView.visibility = View.VISIBLE
        if (ringEntryId != 0L) history.setDescription(ringEntryId, text)
    }

    /**
     * After the answer, a description can still come (an AI takes a few seconds): ask every few seconds, until it came,
     * the call ended, or the ring is too old for Home Assistant to know it.
     */
    private val pollDescription: Runnable = Runnable {
        val config = ringConfig
        if (ringing || ended || description.isNotEmpty() || config == null || config.ringId.isEmpty()) return@Runnable
        if (System.currentTimeMillis() - ringStartedAt > DESCRIPTION_WAIT_MILLIS) return@Runnable
        Thread {
            val poll = QuickClient.ringState(config)
            runOnUiThread {
                poll?.description?.let { showDescription(it) }
                if (description.isEmpty() && !ended) window.decorView.postDelayed(pollDescription, DESCRIPTION_POLL_MILLIS)
            }
        }.start()
    }

    /** Tells Home Assistant this phone answered, so the others stop ringing. */
    private fun tellAnswered() {
        val config = ringConfig ?: return
        if (config.ringId.isEmpty()) return
        Thread { QuickClient.answered(config) }.start()
    }

    private val circleOutline = object : ViewOutlineProvider() {
        override fun getOutline(view: View, outline: Outline) {
            val r = minOf(view.width, view.height) / 2
            outline.setOval(view.width / 2 - r, view.height / 2 - r, view.width / 2 + r, view.height / 2 + r)
        }
    }

    /** A fresh ring that arrived with the package (not an intercom opened from the list), or the settings' test ring. */
    private fun shouldRing(resolved: Doorbell.Result): Boolean {
        if (ringing || resolved !is Doorbell.Result.Found || intent === lastRungIntent) return false
        val test = intent.getBooleanExtra("test_ring", false)
        val fresh = resolved.config.issued == 0L || System.currentTimeMillis() / 1000 - resolved.config.issued <= RING_FRESH_SECONDS
        val ring = test || (resolved.fromIntent && resolved.config.ring && fresh)
        if (ring) lastRungIntent = intent
        return ring
    }

    private fun startRinging(config: CameraConfig) {
        ringing = true
        ringConfig = config
        description = ""
        descView.visibility = View.GONE
        ringStartedAt = System.currentTimeMillis()
        window.decorView.post(pollAnswered)
        lostWhileRinging = false
        ringEntryId = System.currentTimeMillis()
        ringPictureTaken = false
        history.add(RingHistory.Entry(ringEntryId, config.id, config.name, RingHistory.PENDING, null, config.frigateUrl, config.frigateCamera))
        ringOverlay.alpha = 1f
        ringOverlay.visibility = View.VISIBLE
        ringOverlay.begin(config.name)
        callRoot.setBackgroundColor(Color.TRANSPARENT)
        headerView.visibility = View.GONE
        topRow.visibility = View.GONE
        controls.visibility = View.GONE
        actionsRow.visibility = View.GONE
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        videoView.outlineProvider = circleOutline
        videoView.clipToOutline = true
        fitVideo()
        positionBadge()
        ringPlayer = RingPlayer(this).also { player -> runCatching { player.start(RingSettings(this)) }.onSuccess { mark(it) }.onFailure { mark("ring failed: ${it.javaClass.simpleName}") } }
        window.decorView.postDelayed(ringTimeout, RingSettings(this).ringSeconds * 1000L)
    }

    /** The quick options of this intercom, on the ring screen and on the call screen. */
    private fun setQuick(config: CameraConfig) {
        val press = { option: QuickOption, chip: QuickChip -> pressQuick(config, option, chip) }
        quickRow.set(config.quick, press)
        quickRow.visibility = if (config.quick.isEmpty()) View.GONE else View.VISIBLE
        ringOverlay.setQuick(config.quick, press)
        doorSlot.removeAllViews()
        doorChip(config)?.let { doorSlot.addView(it, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT)) }
        doorSlot.visibility = if (config.openDoor) View.VISIBLE else View.GONE
        ringOverlay.setDoor(doorChip(config))
        hasQuick = config.quick.isNotEmpty() || config.openDoor
        actionsRow.visibility = if (hasQuick && !ringing) View.VISIBLE else View.GONE
    }

    /** The fixed "Open door" button: big, hold to confirm, not one of the quick options. Null when the intercom has no door button. */
    private fun doorChip(config: CameraConfig): QuickChip? {
        if (!config.openDoor) return null
        return QuickChip(this, QuickOption(0, getString(R.string.open_door), "door", hold = true, door = true), horizontal = true) { chip -> pressDoor(config, chip) }.apply {
            background = Ui.surface(this@CallActivity, 0xFF173A2A.toInt(), 18, Ui.GREEN)
        }
    }

    private fun pressDoor(config: CameraConfig, chip: QuickChip) {
        chip.busy()
        Thread {
            val result = QuickClient.openDoor(config)
            runOnUiThread {
                chip.done(result is QuickClient.Result.Sent)
                when (result) {
                    QuickClient.Result.Sent -> if (ringing) { ringPlayer?.stop(); history.setOutcome(ringEntryId, RingHistory.ANSWERED); tellAnswered() }
                    QuickClient.Result.NeedsRepair -> Banner.show(this, getString(R.string.quick_repair))
                    QuickClient.Result.NoChannel -> Banner.show(this, getString(R.string.quick_no_channel))
                    is QuickClient.Result.Failed -> Banner.show(this, if (result.reason == "Home Assistant has nothing for this") getString(R.string.update_integration_door) else result.reason)
                }
            }
        }.start()
    }

    /** Asks Home Assistant to do it; pressing one while it rings also silences the ring, since the person has acted. */
    private fun pressQuick(config: CameraConfig, option: QuickOption, chip: QuickChip) {
        chip.busy()
        Thread {
            val result = QuickClient.press(config, option.id)
            runOnUiThread {
                chip.done(result is QuickClient.Result.Sent)
                when (result) {
                    QuickClient.Result.Sent -> if (ringing) { ringPlayer?.stop(); history.setOutcome(ringEntryId, RingHistory.ANSWERED); tellAnswered() }
                    QuickClient.Result.NeedsRepair -> Banner.show(this, getString(R.string.quick_repair))
                    QuickClient.Result.NoChannel -> Banner.show(this, getString(R.string.quick_no_channel))
                    is QuickClient.Result.Failed -> Banner.show(this, result.reason)
                }
            }
        }.start()
    }

    /** Puts the live video (and the snapshot under it) over the ring screen's badge slot. */
    private fun positionBadge() {
        ringOverlay.post {
            val slot = ringOverlay.badgeSlot
            if (!ringing || slot.width == 0 || videoView.width == 0) return@post
            val s = IntArray(2); slot.getLocationInWindow(s)
            val v = IntArray(2); videoView.getLocationInWindow(v)
            videoView.translationX += s[0] + slot.width / 2f - (v[0] + videoView.width / 2f)
            videoView.translationY += s[1] + slot.height / 2f - (v[1] + videoView.height / 2f)
            syncSnapshot()
        }
    }

    /** The call screen as it is without a ring: the ring screen gone, the video full size again. */
    private fun leaveRingMode() {
        ringing = false
        window.decorView.removeCallbacks(ringTimeout)
        window.decorView.removeCallbacks(pollAnswered)
        ringPlayer?.stop()
        ringPlayer = null
        ringOverlay.popup.hide()
        videoView.clipToOutline = false
        videoView.translationX = 0f
        videoView.translationY = 0f
        callRoot.setBackgroundColor(Ui.BG)
        headerView.visibility = View.VISIBLE
        topRow.visibility = View.VISIBLE
        controls.visibility = View.VISIBLE
        actionsRow.visibility = if (hasQuick) View.VISIBLE else View.GONE
        fitVideo()
        ringOverlay.animate().alpha(0f).setDuration(220).withEndAction { ringOverlay.visibility = View.GONE; ringOverlay.end() }.start()
    }

    /**
     * Answered: the sound and vibration stop, and the one call starts with video, the door's sound and the microphone.
     * While it rang there was no stream (the default) or a video-only one (live video while ringing), which is replaced.
     */
    private fun answer() {
        if (!ringing) return
        history.setOutcome(ringEntryId, RingHistory.ANSWERED)
        tellAnswered()
        leaveRingMode()
        enterCallAudio()
        val config = currentConfig ?: return
        showCall()
        failures = 0
        callStart = 0L  // the call's time counts from the answer, not from the ring
        audioRetried = false
        restartSession(config, true)
        updateButton()
        if (description.isEmpty()) window.decorView.postDelayed(pollDescription, DESCRIPTION_POLL_MILLIS)
    }

    private fun deny() = endRing(RingHistory.DENIED)

    /** The ring is over without this phone answering: write it down, tell the person if it was missed, and close. */
    private fun endRing(outcome: String) {
        window.decorView.removeCallbacks(ringTimeout)
        window.decorView.removeCallbacks(pollAnswered)
        ringPlayer?.stop()
        ringPlayer = null
        ringOverlay.end()
        ringing = false
        history.setOutcome(ringEntryId, outcome)
        if (outcome == RingHistory.MISSED) notifyMissed()
        disconnect()
        finishAndRemoveTask()
    }

    private fun notifyMissed() {
        val entry = history.list().firstOrNull { it.id == ringEntryId } ?: return
        val picture = history.imageFile(entry)?.let { android.graphics.BitmapFactory.decodeFile(it.path) }
        MissedNotification.show(this, entry, picture)
    }

    /** A frame from the live video, taken while it rings, for the history and the missed-ring notification. */
    private fun captureRingPicture() {
        if (!ringing || ringPictureTaken || videoW <= 0 || videoH <= 0 || !videoView.isAvailable) return
        ringPictureTaken = true
        val bitmap = videoView.getBitmap(640, 640 * videoH / videoW) ?: return
        val jpeg = java.io.ByteArrayOutputStream().also { bitmap.compress(android.graphics.Bitmap.CompressFormat.JPEG, 82, it) }.toByteArray()
        val id = ringEntryId
        Thread { history.setImage(id, jpeg) }.start()
    }

    private fun onFirstFrame() {
        if (firstFrame) return
        firstFrame = true
        mark("first frame")
        snapshotView.animate().alpha(0f).setDuration(200).withEndAction { snapshotView.visibility = View.GONE; snapshotView.alpha = 1f }.start()
        if (ringing) window.decorView.postDelayed({ captureRingPicture() }, 900)  // a moment in, when the picture has settled
    }

    /** Home Assistant's snapshot of this ring, shown until the video comes; it may take a second or two to exist. */
    private fun loadSnapshot(config: CameraConfig) {
        if (config.ha.isEmpty() || config.app.isEmpty()) return
        val id = ringEntryId
        Thread {
            for (attempt in 0 until SNAPSHOT_TRIES) {
                val jpeg = QuickClient.snapshot(config)
                if (jpeg != null) {
                    val bitmap = android.graphics.BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size) ?: return@Thread
                    runOnUiThread {
                        if (currentConfig?.id != config.id) return@runOnUiThread
                        if (ringing && id == ringEntryId && !ringPictureTaken) Thread { history.setImage(id, jpeg) }.start()
                        if (!firstFrame) { snapshotView.setImageBitmap(bitmap); snapshotView.visibility = View.VISIBLE; syncSnapshot() }
                    }
                    return@Thread
                }
                Thread.sleep(1000)
            }
        }.start()
    }

    private fun enterCallAudio() {
        callMode = CallMode(this).also { Log.i(TAG, it.enter() ?: "call mode already on") }
        (getSystemService(AUDIO_SERVICE) as AudioManager).let { it.setStreamVolume(AudioManager.STREAM_VOICE_CALL, it.getStreamMaxVolume(AudioManager.STREAM_VOICE_CALL), 0) }
    }

    @Deprecated("Back while it rings means deny.")
    override fun onBackPressed() {
        if (ringing) deny() else { disconnect(); finishAndRemoveTask() }
    }

    override fun onStop() {
        super.onStop()
        if (isChangingConfigurations) return
        if (ringing) {
            ringPlayer?.stop()  // the person left or switched the screen off: silence, but the ring screen stays until it times out
            if (session != null) { sessionGen++; closeSession(); mark("live ring video closed: screen left") }  // an answer opens the call again
            return
        }
        // In the background or with the screen off nobody is on the call: hang up, and come back when the screen does.
        if (currentConfig != null && !ended) { endCall(getString(R.string.ended_background), "screen left"); endedInBackground = true }
    }

    override fun onStart() {
        super.onStart()
        // Back in the foreground: the options may have been changed in Configure meanwhile.
        if (!ringing) (homeConfig ?: currentConfig)?.let { refreshConfig(it) }
        if (endedInBackground && ended && !ringing) { mark("screen back: calling again"); reconnect() }
    }

    private fun connect() {
        t0 = SystemClock.elapsedRealtime()
        val resolved = Doorbell(this).resolve(intent)
        val config = when (val found = resolved) {
            is Doorbell.Result.Found -> found.config
            is Doorbell.Result.Failed -> { showNoCamera(found.reason); return }
            is Doorbell.Result.Choose -> { showChooser(found.cameras); return }
            Doorbell.Result.None -> { showNoCamera(getString(R.string.not_configured)); return }
        }
        // Opened by hand (not by a ring): straight into the call, unless Settings says "Messages screen (no video)":
        // then the main screen, with no video and no WebRTC, where a message holds the bus only while it plays.
        if (resolved is Doorbell.Result.Found && resolved.fromIntent && config.issued > 0 && intentArrivedMs > 0) {
            DiagLog.log(this, "ring package issued ${config.issued} (unix s), intent ${intentArrivedMs - config.issued * 1000} ms later (HA -> phone, both clocks)")
            intentArrivedMs = 0
        }
        val byHand = !resolved.let { it is Doorbell.Result.Found && it.fromIntent } && !intent.getBooleanExtra("test_ring", false)
        if (byHand) refreshConfig(config)
        if (byHand && !ringing && OpenSettings(this).messagesScreen && config.quick.any { it.message }) { showHome(config); return }
        startCall(resolved, config)
    }

    /**
     * Asks Home Assistant for the intercom's current package (quick options, name, open door...) over the sealed
     * channel, keeps it, and shows the changes: what was changed in Configure is known without a ring.
     */
    private fun refreshConfig(config: CameraConfig) {
        val now = SystemClock.elapsedRealtime()
        if (now - lastRefresh < 5000) return  // opening fires several of these at once
        lastRefresh = now
        Thread {
            val pkg = QuickClient.config(config) ?: return@Thread
            val fresh = Doorbell(this).store(pkg) ?: return@Thread
            runOnUiThread {
                if (isFinishing || ringing || fresh.id != config.id) return@runOnUiThread
                val shown = homeConfig ?: currentConfig ?: return@runOnUiThread
                if (shown.id != fresh.id || (shown.quick == fresh.quick && shown.name == fresh.name && shown.openDoor == fresh.openDoor)) return@runOnUiThread
                mark("options updated from Home Assistant")
                if (homeConfig != null) { showHome(fresh); return@runOnUiThread }
                currentConfig = fresh
                title.text = fresh.name
                setQuick(fresh)
            }
        }.start()
    }

    /** The main screen of an intercom: its name, the message options, and a button to view and talk. Nothing streams. */
    private fun showHome(config: CameraConfig) {
        homeConfig = config
        showEmpty(R.drawable.ic_speaker, getString(R.string.home_hint), getString(R.string.view_and_talk)) { startCall(null, config) }
        title.text = config.name
        emptyImage.visibility = View.GONE  // room for the door button and four messages
        doorChip(config)?.let { emptyChoices.addView(it, Ui.lp(context = this, bottom = 16)) }
        emptyChoices.addView(Ui.text(this, getString(R.string.home_messages), 15f, Ui.MUTED, bold = true), Ui.lp(context = this, bottom = 8))
        val row = QuickRow(this, vertical = true)
        row.set(config.quick.filter { it.message }) { option, chip -> pressQuick(config, option, chip) }
        emptyChoices.addView(row, Ui.lp(context = this, bottom = 16))
        mark("main screen: no stream")
    }

    private fun startCall(resolved: Doorbell.Result?, config: CameraConfig) {
        homeConfig = null
        title.text = config.name
        audioRetried = false
        ended = false; endedInBackground = false
        setQuick(config)
        currentConfig = config
        rtc = config.webrtc
        failures = 0
        needFresh = false
        if (resolved != null && shouldRing(resolved)) startRinging(config)
        loadSnapshot(config)
        if (!networkUp()) { showDisconnected(getString(R.string.no_network), getString(R.string.banner_no_network)); return }
        showCall()
        if (!ringing) enterCallAudio()  // while it rings there is no voice call
        startAllowedSession(config)
    }

    /** Opens the session the ring state allows: none while it rings (unless live video is on), else the full call. */
    private fun startAllowedSession(config: CameraConfig) {
        when (RingPolicy.session(ringing, config.liveRing)) {
            RingPolicy.Session.NONE -> mark("ringing with the snapshot only, no stream until answered")
            RingPolicy.Session.VIDEO_ONLY -> restartSession(config, false)
            RingPolicy.Session.FULL -> restartSession(config, true)
        }
    }

    /**
     * Starts (again) the WebRTC call: with sound and microphone, or video only. The signed signalling address is renewed
     * over the encrypted app channel when it is about to expire, or after a failed attempt.
     */
    private fun restartSession(config: CameraConfig, withAudio: Boolean) {
        closeSession()
        val gen = ++sessionGen
        sessionAudio = withAudio
        connected = false
        updateButton()
        val current = rtc
        val fresh = needFresh || current == null || current.expires - System.currentTimeMillis() / 1000 < SIGNATURE_MARGIN_SECONDS
        Thread {
            val chosen = if (fresh) QuickClient.webrtc(config) ?: current else current
            runOnUiThread {
                if (gen != sessionGen || isFinishing) return@runOnUiThread
                val url = config.wsUrl(chosen)
                if (chosen == null || url == null) { sessionFailed(gen, config, "no signalling address"); return@runOnUiThread }
                rtc = chosen
                needFresh = false
                mark("connecting ${if (withAudio) "audio+video" else "video"}")
                session = WebRtcSession(this, WebRtcSession.egl, videoView, url, chosen.iceServers, withAudio, withAudio && micAllowed(), TalkSettings(this).echoCancel, object : WebRtcSession.Listener {
                    override fun onConnected() = runOnUiThread { if (gen == sessionGen) sessionUp() }
                    override fun onFailed(reason: String) = runOnUiThread { sessionFailed(gen, config, reason) }
                    override fun onRoundTrip(millis: Int) = runOnUiThread { if (gen == sessionGen) { roundTrip = millis; updateStrip() } }
                    override fun onStats(stats: WebRtcSession.Stats) = runOnUiThread { if (gen == sessionGen) onSessionStats(config, stats) }
                }).also { it.start() }
            }
        }.start()
    }

    /** Diagnostics on screen and in the log, and the silent-audio check. */
    private fun onSessionStats(config: CameraConfig, stats: WebRtcSession.Stats) {
        val since = SystemClock.elapsedRealtime() - connectedAt
        val line = "${if (sessionAudio) "call" else "video-only"} ${since / 1000}s ${stats.line()}"
        diagText.text = line
        if (statsTicks++ % 5 == 0) DiagLog.log(this, line)  // every 10 s
        if (sessionAudio && !audioRetried && AudioWatch.silent(stats, since)) {
            audioRetried = true
            DiagLog.log(this, "no door audio after ${since / 1000}s with video playing: starting the call again once ($line)")
            Log.w(TAG, "silent audio, retrying once: $line")
            restartSession(config, true)
        }
    }

    private fun sessionUp() {
        mark("call connected")
        connectedAt = SystemClock.elapsedRealtime()
        statsTicks = 0
        connected = true
        failures = 0
        if (disconnected) showCall()
        startTimer()
        updateButton()
    }

    /** Lost: try again quietly with a growing pause (1, 2, 4, 8 s...), then show the "disconnected" screen with its own retry. */
    private fun sessionFailed(gen: Int, config: CameraConfig, reason: String) {
        if (gen != sessionGen) return
        Log.w(TAG, "call lost: $reason")
        DiagLog.log(this, "call lost: $reason")
        session = null
        connected = false
        needFresh = true
        roundTrip = -1
        pressed = false; locked = false
        updateButton()
        failures++
        if (failures > MAX_QUIET_RETRIES && !ringing) {
            showDisconnected(getString(R.string.camera_disconnected), getString(R.string.banner_camera_lost))
            return
        }
        val delay = minOf(1L shl (failures - 1).coerceAtMost(4), 15L) * 1000
        window.decorView.postDelayed({ if (gen == sessionGen && !disconnected && !ended && currentConfig?.id == config.id) restartSession(config, sessionAudio) }, delay)
    }

    private fun closeSession() {
        session?.close()
        session = null
        connected = false
    }

    private fun disconnect() {
        sessionGen++  // late answers of the old call are ignored
        closeSession()
        currentConfig = null
        roundTrip = -1
        callMode?.leave(); callMode = null
        pressed = false; locked = false
        callStart = 0L; firstFrame = false
    }

    override fun onResume() {
        super.onResume()
        Banner.showPending(this)
        // Back from Settings: if the intercom in use was removed there, stop it now and pick another.
        val inUse = currentConfig
        if (inUse != null && !ringing && Doorbell(this).list().none { it.id == inUse.id }) {
            setIntent(android.content.Intent(this, CallActivity::class.java))
            disconnect(); connect()
        }
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        logIntent(intent)
        // A new ring while the screen is open: show that intercom.
        if (ringing) leaveRingMode()
        disconnect(); connect()
    }

    private fun logIntent(intent: android.content.Intent) {
        // Debug builds only, for tests from the command line: `--es debug_pair <pairing code>` pairs this phone.
        if (BuildConfig.DEBUG) intent.getStringExtra("debug_pair")?.let { runCatching { KeyVault.save(Sealed.parsePairing(it)) } }
        Log.i(TAG, "intent: action=${intent.action} extras=${intent.extras?.keySet()?.joinToString()}")
        // When the intent reached the app (wall clock, ms), to measure Home Assistant -> phone delivery of a ring.
        if (intent.hasExtra("blob") || intent.getBooleanExtra("test_ring", false)) {
            intentArrivedMs = System.currentTimeMillis()
            DiagLog.log(this, "intent arrived at ${java.text.SimpleDateFormat("HH:mm:ss.SSS", java.util.Locale.ROOT).format(java.util.Date(intentArrivedMs))}")
        }
    }

    override fun onDestroy() {
        if (ringing) { ringing = false; history.setOutcome(ringEntryId, RingHistory.MISSED); notifyMissed() }  // swiped away while it rang
        runCatching { (getSystemService(CONNECTIVITY_SERVICE) as android.net.ConnectivityManager).unregisterNetworkCallback(networkCallback) }
        emptyButton.removeCallbacks(countdown)
        window.decorView.removeCallbacks(ringTimeout)
        window.decorView.removeCallbacks(pollAnswered)
        window.decorView.removeCallbacks(pollDescription)
        window.decorView.removeCallbacks(networkGrace)
        ringPlayer?.stop()
        timer.removeCallbacks(tick); disconnect(); super.onDestroy()
    }
}
