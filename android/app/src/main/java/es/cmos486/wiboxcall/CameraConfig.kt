package es.cmos486.wiboxcall

import org.json.JSONObject

/**
 * A shortcut on the ringing, call and main screens: how it is drawn. What it does is kept in Home Assistant; the phone
 * only knows whether it speaks a message at the door ([message]) and whether it opens the door after it ([door]).
 */
data class QuickOption(val id: Int, val label: String, val icon: String, val hold: Boolean, val message: Boolean = false, val door: Boolean = false) {
    companion object { const val MAX = 4 }
}

/** Where the call's WebRTC signalling goes: a signed path on Home Assistant, valid until [expires] (unix seconds). */
data class WebRtcConfig(val wsPath: String, val expires: Long, val iceServers: List<String>) {
    companion object {
        fun fromJson(o: JSONObject?): WebRtcConfig? {
            if (o == null || o.optString("ws").isEmpty()) return null
            val ice = o.optJSONArray("ice")
            return WebRtcConfig(o.getString("ws"), o.optLong("exp", 0), if (ice == null) emptyList() else (0 until ice.length()).map { ice.getString(it) })
        }
    }
}

/** Everything the call screen needs to know about one intercom, from the package Home Assistant sent. */
data class CameraConfig(val id: String, val name: String, val ring: Boolean = false, val issued: Long = 0,
    val quick: List<QuickOption> = emptyList(), val ha: String = "", val app: String = "", val phoneId: String = "",
    val frigateUrl: String = "", val frigateCamera: String = "", val ringId: String = "", val webrtc: WebRtcConfig? = null,
    /** Live video while it rings: off unless Home Assistant says so, since a viewer can hold the intercom bus. */
    val liveRing: Boolean = false,
    /** Seconds after which the app hangs up a call (Home Assistant's "Maximum call length"). */
    val maxCall: Int = CallLimit.DEFAULT_SECONDS,
    /** The intercom has an open door button: the app shows its fixed "Open door" button (hold to confirm). */
    val openDoor: Boolean = false) {

    /** The full wss:// address of the signalling socket, from the Home Assistant address and the signed path. */
    fun wsUrl(rtc: WebRtcConfig? = webrtc): String? {
        if (rtc == null || ha.isEmpty()) return null
        val base = ha.trimEnd('/')
        val ws = when {
            base.startsWith("https://") -> "wss://" + base.removePrefix("https://")
            base.startsWith("http://") -> "ws://" + base.removePrefix("http://")
            else -> return null
        }
        return ws + rtc.wsPath
    }

    companion object {
        /** From the integration's sealed package, once opened. */
        fun fromPackageJson(json: ByteArray): CameraConfig {
            val root = JSONObject(String(json, Charsets.UTF_8))
            return CameraConfig(root.getString("doorbell"), root.getString("name"), root.optBoolean("ring", false), root.optLong("issued", 0),
                quick(root), root.optString("ha"), root.optString("app"), "",
                root.optJSONObject("frigate")?.optString("url").orEmpty(), root.optJSONObject("frigate")?.optString("camera").orEmpty(), root.optString("ringId"),
                WebRtcConfig.fromJson(root.optJSONObject("webrtc")), root.optBoolean("liveRing", false),
                CallLimit.clamp(root.optInt("maxCall", CallLimit.DEFAULT_SECONDS)), root.optBoolean("openDoor", false))
        }

        private fun quick(root: JSONObject): List<QuickOption> {
            val array = root.optJSONArray("buttons") ?: return emptyList()
            return (0 until minOf(array.length(), QuickOption.MAX)).map { i ->
                val o = array.getJSONObject(i)
                QuickOption(o.getInt("id"), o.getString("label"), o.optString("icon", "door"), o.optBoolean("hold", false), o.optBoolean("msg", false), o.optBoolean("door", false))
            }
        }
    }
}
