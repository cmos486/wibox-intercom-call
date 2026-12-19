package es.cmos486.wiboxcall

import android.content.Context
import android.util.Log
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import org.webrtc.AudioTrack
import org.webrtc.DataChannel
import org.webrtc.DefaultVideoDecoderFactory
import org.webrtc.EglBase
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.MediaStreamTrack
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpReceiver
import org.webrtc.RtpTransceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.SoftwareVideoEncoderFactory
import org.webrtc.VideoSink
import org.webrtc.VideoTrack
import org.webrtc.audio.JavaAudioDeviceModule

/**
 * One WebRTC call with go2rtc, signalled through the Home Assistant WebSocket proxy of the AlexxIT/WebRTC integration,
 * exactly as the wibox-intercom-video-card does it:
 *
 *   1. offer first: [mic sendonly] + video recvonly + [audio recvonly]   (go2rtc cannot renegotiate, so the mic
 *      m-line must be in the first offer; push-to-talk only enables or disables the track)
 *   2. socket open -> {"type":"webrtc/offer","value":sdp}, then the local candidates gathered meanwhile
 *   3. {"type":"webrtc/answer"} -> remote description; {"type":"webrtc/candidate","value":"candidate:..."} both ways,
 *      "" marks the end of the local candidates
 *   4. the socket stays open for the whole call (closing it ends the session in go2rtc); a keepalive every 30 s
 *
 * Media goes straight to go2rtc's WebRTC port (a public candidate through STUN), never through Home Assistant.
 * Every WebRTC object is touched only on [exec], one thread, so callbacks from the socket and the peer connection
 * never race each other.
 */
class WebRtcSession(
    context: Context,
    private val egl: EglBase,
    private val video: VideoSink,
    private val wsUrl: String,
    private val iceServers: List<String>,
    private val withAudio: Boolean,
    private val withMic: Boolean,
    private val echoCancel: Boolean,
    private val listener: Listener,
) {
    interface Listener {
        fun onConnected()
        /** The call is over and will not come back by itself: the caller decides whether to try again. */
        fun onFailed(reason: String)
        fun onRoundTrip(millis: Int)
        /** Every stats tick (2 s): what arrives, for the diagnostics and the silent-audio check. */
        fun onStats(stats: Stats) {}
    }

    /** One stats reading. Counters are totals since the session started; -1 when the stats did not say. */
    data class Stats(
        val ice: String,
        val peer: String,
        val videoTrack: Boolean,
        val audioTrack: Boolean,
        val videoFrames: Long,
        val audioBytes: Long,
        val audioPackets: Long,
        val audioLevel: Double,
        val audioCodec: String,
        val rttMillis: Int,
    ) {
        fun line(): String = "ice=$ice pc=$peer tracks=${if (videoTrack) "V" else "-"}${if (audioTrack) "A" else "-"} " +
            "frames=$videoFrames audioBytes=$audioBytes audioPkts=$audioPackets level=${"%.3f".format(java.util.Locale.ROOT, audioLevel)} codec=$audioCodec rtt=${rttMillis}ms"
    }

    private val appContext = context.applicationContext
    private val exec = Executors.newSingleThreadScheduledExecutor { Thread(it, "webrtc-session") }
    private var factory: PeerConnectionFactory? = null
    private var adm: JavaAudioDeviceModule? = null
    private var pc: PeerConnection? = null
    private var socket: WebSocket? = null
    private var micTrack: AudioTrack? = null
    private var micSource: org.webrtc.AudioSource? = null
    private var remoteAudio: AudioTrack? = null
    private var remoteVolume = 1.0
    private var remoteVideo = false
    private var iceState = "new"
    private var peerState = "new"
    private var offerSent = false
    private var connected = false
    private var closed = false
    private val localCandidates = mutableListOf<String>()
    private val remoteCandidates = mutableListOf<String>()
    private var keepAlive: ScheduledFuture<*>? = null
    private var statsTimer: ScheduledFuture<*>? = null
    private var connectTimer: ScheduledFuture<*>? = null

    val hasMic: Boolean get() = micTrack != null

    /** Runs on the session's thread; after the end, late callbacks are dropped. */
    private fun post(block: () -> Unit) {
        try { exec.execute(block) } catch (e: java.util.concurrent.RejectedExecutionException) { }
    }

    fun start() = post { runCatching { open() }.onFailure { fail("start: ${it.message}") } }

    /** Push-to-talk: the microphone track is sent, or muted. */
    fun setMicEnabled(on: Boolean) = post { if (!closed) micTrack?.setEnabled(on) }

    /** The door's loudness, 0..1 (turned down while the person talks, against echo). */
    fun setRemoteVolume(volume: Double) = post { remoteVolume = volume; if (!closed) remoteAudio?.setVolume(volume) }

    fun close() = post {
        if (closed) return@post
        closed = true
        teardown()
        exec.shutdown()
    }

    private fun open() {
        initOnce(appContext)
        val builder = PeerConnectionFactory.builder()
            .setVideoDecoderFactory(DefaultVideoDecoderFactory(egl.eglBaseContext))
            .setVideoEncoderFactory(SoftwareVideoEncoderFactory())
        if (withAudio) {
            adm = JavaAudioDeviceModule.builder(appContext)
                .setUseHardwareAcousticEchoCanceler(echoCancel)
                .setUseHardwareNoiseSuppressor(echoCancel)
                .createAudioDeviceModule()
                .also { builder.setAudioDeviceModule(it) }
        }
        val f = builder.createPeerConnectionFactory()
        factory = f

        val servers = iceServers.map { PeerConnection.IceServer.builder(it).createIceServer() }
        val config = PeerConnection.RTCConfiguration(servers).apply {
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
            bundlePolicy = PeerConnection.BundlePolicy.MAXBUNDLE
        }
        val peer = f.createPeerConnection(config, observer) ?: return fail("no peer connection")
        pc = peer

        if (withAudio && withMic) {
            val constraints = MediaConstraints().apply {
                mandatory.add(MediaConstraints.KeyValuePair("googEchoCancellation", echoCancel.toString()))
                mandatory.add(MediaConstraints.KeyValuePair("googNoiseSuppression", "true"))
                mandatory.add(MediaConstraints.KeyValuePair("googAutoGainControl", "true"))
            }
            val source = f.createAudioSource(constraints)
            micSource = source
            val track = f.createAudioTrack("mic", source).apply { setEnabled(false) }
            micTrack = track
            // sendonly mic -> go2rtc -> WiBox ONVIF backchannel (trackID=2, PCMA)
            peer.addTransceiver(track, RtpTransceiver.RtpTransceiverInit(RtpTransceiver.RtpTransceiverDirection.SEND_ONLY, listOf("local")))
        }
        peer.addTransceiver(MediaStreamTrack.MediaType.MEDIA_TYPE_VIDEO, RtpTransceiver.RtpTransceiverInit(RtpTransceiver.RtpTransceiverDirection.RECV_ONLY))
        if (withAudio) {
            peer.addTransceiver(MediaStreamTrack.MediaType.MEDIA_TYPE_AUDIO, RtpTransceiver.RtpTransceiverInit(RtpTransceiver.RtpTransceiverDirection.RECV_ONLY))
        }

        connectTimer = exec.schedule({ if (!connected && !closed) fail("timeout") }, CONNECT_TIMEOUT_SECONDS, TimeUnit.SECONDS)
        peer.createOffer(object : SdpAdapter("createOffer") {
            override fun onCreateSuccess(desc: SessionDescription) {
                post {
                    if (closed) return@post
                    peer.setLocalDescription(object : SdpAdapter("setLocal") {
                        override fun onSetSuccess() { post { openSocket() } }
                    }, desc)
                }
            }
        }, MediaConstraints())
    }

    private fun openSocket() {
        if (closed) return
        Log.i(TAG, "opening signalling socket")
        socket = http.newWebSocket(Request.Builder().url(wsUrl).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) = post {
                if (closed || webSocket !== socket) return@post
                val sdp = pc?.localDescription?.description ?: return@post fail("no offer")
                send("webrtc/offer", sdp)
                offerSent = true
                // ICE gathering started at setLocalDescription, before the socket was open: replay what was found,
                // only now, since go2rtc drops candidates that arrive before the offer.
                localCandidates.forEach { send("webrtc/candidate", it) }
                localCandidates.clear()
                keepAlive = exec.scheduleWithFixedDelay({ socket?.send("{\"type\":\"keepalive\"}") }, 30, 30, TimeUnit.SECONDS)
            }

            override fun onMessage(webSocket: WebSocket, text: String) = post { if (!closed && webSocket === socket) onSignal(text) }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = post {
                if (webSocket === socket) fail("socket: ${response?.code ?: ""} ${t.message ?: t.javaClass.simpleName}".trim())
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = post {
                if (webSocket === socket) fail("socket closed $code")
            }
        })
    }

    private fun send(type: String, value: String) {
        socket?.send(JSONObject().put("type", type).put("value", value).toString())
    }

    private fun onSignal(text: String) {
        val msg = runCatching { JSONObject(text) }.getOrNull() ?: return
        val peer = pc ?: return
        when (msg.optString("type")) {
            "webrtc/answer" -> peer.setRemoteDescription(object : SdpAdapter("setRemote") {
                override fun onSetSuccess() {
                    post {
                        remoteCandidates.forEach { addRemote(it) }
                        remoteCandidates.clear()
                    }
                }
            }, SessionDescription(SessionDescription.Type.ANSWER, msg.optString("value")))
            "webrtc/candidate" -> {
                val value = msg.optString("value")
                if (value.isEmpty()) return
                if (peer.remoteDescription == null) remoteCandidates.add(value) else addRemote(value)
            }
            "error" -> fail("go2rtc: ${msg.optString("value")}")
        }
    }

    private fun addRemote(value: String) {
        pc?.addIceCandidate(IceCandidate("0", 0, value))
    }

    private val observer = object : PeerConnection.Observer {
        override fun onIceCandidate(candidate: IceCandidate) = post {
            if (closed) return@post
            if (offerSent) send("webrtc/candidate", candidate.sdp) else localCandidates.add(candidate.sdp)
        }

        override fun onIceGatheringChange(state: PeerConnection.IceGatheringState) = post {
            if (state != PeerConnection.IceGatheringState.COMPLETE || closed) return@post
            if (offerSent) send("webrtc/candidate", "") else localCandidates.add("")
        }

        override fun onConnectionChange(state: PeerConnection.PeerConnectionState) = post {
            Log.i(TAG, "peer connection $state")
            peerState = state.name.lowercase()
            when (state) {
                PeerConnection.PeerConnectionState.CONNECTED -> if (!connected && !closed) {
                    connected = true
                    connectTimer?.cancel(false)
                    statsTimer = exec.scheduleWithFixedDelay({ readStats() }, 1, 2, TimeUnit.SECONDS)
                    listener.onConnected()
                }
                // DISCONNECTED can be a short Wi-Fi/5G handover; WebRTC turns it into FAILED by itself if it does not recover.
                PeerConnection.PeerConnectionState.FAILED -> fail("ice failed")
                PeerConnection.PeerConnectionState.CLOSED -> fail("closed")
                else -> {}
            }
        }

        override fun onTrack(transceiver: RtpTransceiver) = post {
            val track = transceiver.receiver.track() ?: return@post
            when (track) {
                is VideoTrack -> { track.addSink(video); remoteVideo = true }
                is AudioTrack -> { remoteAudio = track; track.setVolume(remoteVolume) }
            }
        }

        override fun onSignalingChange(state: PeerConnection.SignalingState) {}
        override fun onIceConnectionChange(state: PeerConnection.IceConnectionState) = post { iceState = state.name.lowercase() }
        override fun onIceConnectionReceivingChange(receiving: Boolean) {}
        override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>) {}
        override fun onAddStream(stream: MediaStream) {}
        override fun onRemoveStream(stream: MediaStream) {}
        override fun onDataChannel(channel: DataChannel) {}
        override fun onRenegotiationNeeded() {}
        override fun onAddTrack(receiver: RtpReceiver, streams: Array<out MediaStream>) {}
    }

    /** Round trip of the pair of candidates in use (signal bars), and what arrives (diagnostics). */
    private fun readStats() {
        if (closed) return
        val ice = iceState; val peer = peerState; val hasVideo = remoteVideo; val hasAudio = remoteAudio != null
        pc?.getStats { report ->
            val all = report.statsMap.values
            val pair = all.firstOrNull { it.type == "candidate-pair" && it.members["nominated"] == true && it.members["state"] == "succeeded" }
            val rtt = (pair?.members?.get("currentRoundTripTime") as? Double)?.let { (it * 1000).toInt() } ?: -1
            if (rtt >= 0) listener.onRoundTrip(rtt)
            fun num(v: Any?): Long = (v as? Number)?.toLong() ?: -1
            val audio = all.firstOrNull { it.type == "inbound-rtp" && it.members["kind"] == "audio" }
            val video = all.firstOrNull { it.type == "inbound-rtp" && it.members["kind"] == "video" }
            val codec = audio?.members?.get("codecId")?.let { id -> report.statsMap[id]?.members?.get("mimeType") as? String } ?: "-"
            listener.onStats(Stats(ice, peer, hasVideo, hasAudio, num(video?.members?.get("framesDecoded")),
                num(audio?.members?.get("bytesReceived")), num(audio?.members?.get("packetsReceived")),
                (audio?.members?.get("audioLevel") as? Number)?.toDouble() ?: -1.0, codec, rtt))
        }
    }

    private fun fail(reason: String) {
        if (closed) return
        Log.w(TAG, "call failed: $reason")
        closed = true
        teardown()
        exec.shutdown()
        listener.onFailed(reason)
    }

    private fun teardown() {
        keepAlive?.cancel(false); statsTimer?.cancel(false); connectTimer?.cancel(false)
        socket?.close(1000, null); socket = null
        runCatching { pc?.dispose() }; pc = null
        runCatching { micSource?.dispose() }; micSource = null; micTrack = null; remoteAudio = null
        runCatching { factory?.dispose() }; factory = null
        runCatching { adm?.release() }; adm = null
    }

    private open inner class SdpAdapter(private val what: String) : SdpObserver {
        override fun onCreateSuccess(desc: SessionDescription) {}
        override fun onSetSuccess() {}
        override fun onCreateFailure(error: String?) = post { fail("$what: $error") }
        override fun onSetFailure(error: String?) = post { fail("$what: $error") }
    }

    companion object {
        private const val TAG = "WiboxCall"
        const val CONNECT_TIMEOUT_SECONDS = 20L
        private val http by lazy { OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build() }
        @Volatile private var initialized = false

        @Synchronized private fun initOnce(context: Context) {
            if (initialized) return
            PeerConnectionFactory.initialize(PeerConnectionFactory.InitializationOptions.builder(context).createInitializationOptions())
            initialized = true
        }

        /** One EGL context for the app's video rendering. */
        val egl: EglBase by lazy { EglBase.create() }
    }
}
