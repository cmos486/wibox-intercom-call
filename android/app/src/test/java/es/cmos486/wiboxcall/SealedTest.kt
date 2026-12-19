package es.cmos486.wiboxcall

import java.util.Base64
import javax.crypto.spec.SecretKeySpec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/** The same fixed vectors as the integration's tests/test_crypto.py. */
class SealedTest {
    private val key = SecretKeySpec(ByteArray(32) { it.toByte() }, "AES")
    private val vector = "1.a1b2c3d4.ZGVmZ2hpamtsbW5vMzmoREPYerxQAzKN-F9IuzCtaH6rCJwd1fPR_RS2aD9gRgR84-LMqd7cEQ"

    @Test fun opensWhatPythonSealed() {
        assertEquals("""{"v":1,"name":"Front door"}""", String(Sealed.open(key, vector), Charsets.UTF_8))
        assertEquals("a1b2c3d4", Sealed.phoneId(vector))
    }

    @Test fun sealsWhatPythonSealsToo() {
        // Same key, nonce, phone and text as the integration's tests: the two sides produce the same package.
        val nonce = ByteArray(12) { (100 + it).toByte() }
        assertEquals(vector, Sealed.seal(key, "a1b2c3d4", """{"v":1,"name":"Front door"}""".toByteArray(), nonce))
    }

    @Test fun readsTheQuickOptionsFromAPackage() {
        val json = """{"v":1,"doorbell":"x","name":"Door","camera":{"host":"h","port":9000,"user":"u","password":"p"},
            "buttons":[{"id":1,"label":"Open gate","icon":"gate","hold":true},{"id":2,"label":"Reply","icon":"reply","hold":false}],
            "ha":"http://192.0.2.5:8123","app":"abc"}"""
        val config = CameraConfig.fromPackageJson(json.toByteArray())
        assertEquals(listOf(QuickOption(1, "Open gate", "gate", true), QuickOption(2, "Reply", "reply", false)), config.quick)
        assertEquals("http://192.0.2.5:8123", config.ha)
        assertEquals("abc", config.app)
        // A package without them (an older one) has none.
        assertEquals(emptyList<QuickOption>(), CameraConfig.fromPackageJson("""{"v":1,"doorbell":"x","name":"D","camera":{"host":"h","user":"u","password":"p"}}""".toByteArray()).quick)
    }

    @Test fun refusesAChangedPackage() {
        val head = vector.substringBeforeLast('.')
        val body = vector.substringAfterLast('.')
        val flipped = body.substring(0, 5) + (if (body[5] != 'B') 'B' else 'C') + body.substring(6)
        assertThrows(Sealed.SealException::class.java) { Sealed.open(key, "$head.$flipped") }
        // The header is authenticated: another phone id is refused even with the right key.
        assertThrows(Sealed.SealException::class.java) { Sealed.open(key, vector.replace("a1b2c3d4", "ffffffff")) }
        assertThrows(Sealed.SealException::class.java) { Sealed.open(SecretKeySpec(ByteArray(32), "AES"), vector) }
    }

    @Test fun refusesWhatIsNotAPackage() {
        assertThrows(Sealed.SealException::class.java) { Sealed.open(key, "2.a1b2c3d4.AAAA") }
        assertThrows(Sealed.SealException::class.java) { Sealed.open(key, "1.a1b2c3d4.AAAA") }
        assertThrows(Sealed.SealException::class.java) { Sealed.phoneId("nonsense") }
    }

    @Test fun readsAPairingCode() {
        val raw = ByteArray(32) { it.toByte() }
        val code = "wiboxcall1:a1b2c3d4:" + Base64.getUrlEncoder().withoutPadding().encodeToString(raw)
        val pairing = Sealed.parsePairing(code)
        assertEquals("a1b2c3d4", pairing.phoneId)
        assertEquals(raw.toList(), pairing.key.toList())
        assertThrows(Sealed.SealException::class.java) { Sealed.parsePairing("wiboxcall1:a1b2c3d4:AAAA") }  // key too short
        assertThrows(Sealed.SealException::class.java) { Sealed.parsePairing("other:a1b2c3d4:" + code.substringAfterLast(':')) }
    }

    /** The package as the integration's ring.build_package writes it. */
    private val pkg = """{"v":1,"doorbell":"x","name":"Portero","issued":1797700000,"ring":true,"ringId":"call-42",
        "webrtc":{"ws":"/api/webrtc/ws?entity=camera.my_intercom&authSig=abc.def.ghi","exp":1797700300,"ice":["stun:stun.cloudflare.com:3478"]},
        "buttons":[{"id":1,"label":"Abrir puerta","icon":"door","hold":true}],"ha":"https://iot.example.org","app":"hook","frigate":null}"""

    @Test fun readsTheIntercomFromAnOpenedPackage() {
        val config = CameraConfig.fromPackageJson(pkg.toByteArray())
        assertEquals(listOf("x", "Portero", true, 1797700000L, "call-42", "https://iot.example.org", "hook"), listOf(config.id, config.name, config.ring, config.issued, config.ringId, config.ha, config.app))
        assertEquals(WebRtcConfig("/api/webrtc/ws?entity=camera.my_intercom&authSig=abc.def.ghi", 1797700300L, listOf("stun:stun.cloudflare.com:3478")), config.webrtc)
        assertEquals(listOf(QuickOption(1, "Abrir puerta", "door", true)), config.quick)
        assertEquals("", config.frigateUrl)
    }

    @Test fun theSignallingAddressFollowsTheHomeAssistantAddress() {
        val config = CameraConfig.fromPackageJson(pkg.toByteArray())
        assertEquals("wss://iot.example.org/api/webrtc/ws?entity=camera.my_intercom&authSig=abc.def.ghi", config.wsUrl())
        assertEquals("ws://192.0.2.5:8123/api/webrtc/ws?entity=camera.my_intercom&authSig=abc.def.ghi", config.copy(ha = "http://192.0.2.5:8123/").wsUrl())
        assertEquals(null, config.copy(ha = "").wsUrl())
        assertEquals(null, config.copy(webrtc = null).wsUrl())
        // A renewed address replaces the one from the package.
        assertEquals("wss://iot.example.org/new", config.wsUrl(WebRtcConfig("/new", 0, emptyList())))
    }

    @Test fun anOlderPackageWithoutWebRtcStillOpens() {
        val config = CameraConfig.fromPackageJson("""{"v":1,"doorbell":"x","name":"Portero"}""".toByteArray())
        assertEquals(null, config.webrtc)
        assertEquals(false, config.ring)
        assertEquals(emptyList<QuickOption>(), config.quick)
    }
}
