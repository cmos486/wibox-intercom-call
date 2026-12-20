package es.cmos486.wiboxcall

import java.net.HttpURLConnection
import java.net.URL
import java.security.GeneralSecurityException
import java.security.SecureRandom
import org.json.JSONObject

/**
 * Presses a quick option: tells Home Assistant "option N of this doorbell was pressed" in a message sealed with the key
 * the phone shares with it. Home Assistant decides what that does; the message carries the time and a random id, so a
 * recorded copy is refused.
 */
object QuickClient {
    private const val NOTHING = "Home Assistant has nothing for this"
    const val OLD_INTEGRATION = "old integration"
    sealed class Result {
        object Sent : Result()
        object NoChannel : Result()      // the package did not say where to send it
        object NeedsRepair : Result()    // the stored key cannot seal messages: pair again
        class Failed(val reason: String) : Result()
    }

    /** Blocking: call from a thread. */
    fun press(config: CameraConfig, optionId: Int): Result = send(config, "button", readSeconds = 45) { it.put("button", optionId) }.first  // a message (up to 15 s), the wait, the door

    /** The fixed "Open door" button: Home Assistant presses the intercom's open door button. Blocking. */
    fun openDoor(config: CameraConfig): Result {
        val (result, body) = send(config, "open_door", readSeconds = 15) { }
        if (result is Result.Sent && runCatching { !JSONObject(body).optBoolean("ok") }.getOrDefault(false)) return Result.Failed("Home Assistant has no open door button")
        return result
    }

    /** What message option [optionId] says, as a WAV made by Home Assistant (the intercom is not used). Null on failure. Blocking. */
    fun preview(config: CameraConfig, optionId: Int): ByteArray? {
        val (result, body) = send(config, "preview", readSeconds = 40) { it.put("button", optionId) }
        if (result !is Result.Sent) return null
        val key = KeyVault.get(config.phoneId) ?: return null
        return runCatching {
            val wav = JSONObject(String(Sealed.open(key, JSONObject(body).getString("sealed")), Charsets.UTF_8)).getString("wav")
            java.util.Base64.getDecoder().decode(wav)
        }.getOrNull()
    }

    /** This phone answered the ring: Home Assistant tells the other phones to stop. Blocking. */
    fun answered(config: CameraConfig): Result = send(config, "answered") { it.put("ring", config.ringId) }.first

    /** What Home Assistant knows of a ring: its state, and the description sent for it (sealed for this phone), if any. */
    class RingPoll(val state: String, val description: String?)

    /** The ring's state in Home Assistant ("ringing", "answered", "missed" or "unknown") and its description. Null when it could not be asked. Blocking. */
    fun ringState(config: CameraConfig): RingPoll? {
        val (result, body) = send(config, "poll", readSeconds = 5) { it.put("ring", config.ringId) }
        if (result !is Result.Sent) return null
        val json = runCatching { JSONObject(body) }.getOrNull() ?: return null
        val description = json.optString("sealed").takeIf { it.isNotEmpty() }?.let { sealed ->
            val key = KeyVault.get(config.phoneId) ?: return@let null
            runCatching { JSONObject(String(Sealed.open(key, sealed), Charsets.UTF_8)).optString("desc").trim() }.getOrNull()
        }?.takeIf { it.isNotEmpty() }
        return RingPoll(json.optString("state", "unknown"), description)
    }

    /** Ask Home Assistant to have the Home Assistant app open this app's test screen (the automatic opening). Blocking. */
    fun openTest(config: CameraConfig): Result {
        val (result, body) = send(config, "open_test", readSeconds = 10) { }
        if (result is Result.Failed && result.reason == NOTHING) return Result.Failed(OLD_INTEGRATION)
        if (result is Result.Sent && runCatching { !JSONObject(body).optBoolean("ok") }.getOrDefault(false)) return Result.Failed("Home Assistant does not know this phone")
        return result
    }

    /** A fresh signed signalling address, when the one in the package has expired or the call reconnects. Blocking. */
    fun webrtc(config: CameraConfig): WebRtcConfig? = sealedAnswer(config, "webrtc")?.let { WebRtcConfig.fromJson(it.optJSONObject("webrtc")) }

    /** The snapshot Home Assistant took for this ring, as JPEG bytes; null until there is one. Blocking. */
    fun snapshot(config: CameraConfig): ByteArray? = sealedAnswer(config, "snapshot")?.optString("jpeg")?.takeIf { it.isNotEmpty() }?.let {
        runCatching { java.util.Base64.getDecoder().decode(it) }.getOrNull()
    }

    /** Asks, and opens the sealed answer with the phone's key: what Home Assistant sends back that is meant for this phone only. */
    private fun sealedAnswer(config: CameraConfig, type: String): JSONObject? {
        val (result, body) = send(config, type, readSeconds = 8) { }
        if (result !is Result.Sent) return null
        val key = KeyVault.get(config.phoneId) ?: return null
        return runCatching { JSONObject(String(Sealed.open(key, JSONObject(body).getString("sealed")), Charsets.UTF_8)) }.getOrNull()
    }

    private fun send(config: CameraConfig, type: String, readSeconds: Int = 25, fill: (JSONObject) -> Unit): Pair<Result, String> {
        if (config.ha.isEmpty() || config.app.isEmpty()) return Result.NoChannel to ""
        val key = KeyVault.get(config.phoneId) ?: return Result.NeedsRepair to ""
        val message = JSONObject()
            .put("t", System.currentTimeMillis() / 1000)
            .put("n", ByteArray(8).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) })
            .put("type", type)
            .put("doorbell", config.id)
        fill(message)
        val sealed = try {
            Sealed.seal(key, config.phoneId, message.toString().toByteArray())
        } catch (e: GeneralSecurityException) {
            return Result.NeedsRepair to ""  // a key stored before messages existed can only open packages
        }
        return try {
            val connection = (URL("${config.ha.trimEnd('/')}/api/webhook/${config.app}").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 5000
                readTimeout = readSeconds * 1000  // a press is answered once Home Assistant has run the action
                doOutput = true
                setRequestProperty("Content-Type", "text/plain")
            }
            try {
                connection.outputStream.use { it.write(sealed.toByteArray()) }
                when (val code = connection.responseCode) {
                    200 -> Result.Sent to connection.inputStream.use { String(it.readBytes()) }
                    400, 401 -> Result.Failed("Home Assistant did not accept the message") to ""
                    404 -> Result.Failed(NOTHING) to ""
                    else -> Result.Failed("Home Assistant answered $code") to ""
                }
            } finally {
                connection.disconnect()
            }
        } catch (e: java.net.SocketTimeoutException) {
            Result.Failed("Home Assistant took too long to answer") to ""
        } catch (e: java.io.IOException) {
            Result.Failed("Home Assistant could not be reached") to ""
        }
    }
}
