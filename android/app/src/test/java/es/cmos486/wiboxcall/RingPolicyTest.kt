package es.cmos486.wiboxcall

import es.cmos486.wiboxcall.RingPolicy.Session
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RingPolicyTest {
    @Test fun noStreamWhileRingingByDefault() {
        assertEquals(Session.NONE, RingPolicy.session(ringing = true, liveRing = false))
    }

    @Test fun videoOnlyWhileRingingWhenLiveVideoIsOn() {
        assertEquals(Session.VIDEO_ONLY, RingPolicy.session(ringing = true, liveRing = true))
    }

    @Test fun oneFullCallOnceAnsweredOrOpenedByHand() {
        assertEquals(Session.FULL, RingPolicy.session(ringing = false, liveRing = false))
        assertEquals(Session.FULL, RingPolicy.session(ringing = false, liveRing = true))
    }

    @Test fun liveRingComesFromThePackageAndIsOffWhenMissing() {
        val base = """{"doorbell":"x","name":"Door","ring":true,"ha":"https://ha.example.com"%s}"""
        assertFalse(CameraConfig.fromPackageJson(base.format("").toByteArray()).liveRing)  // v0.1.0 packages
        assertFalse(CameraConfig.fromPackageJson(base.format(""","liveRing":false""").toByteArray()).liveRing)
        assertTrue(CameraConfig.fromPackageJson(base.format(""","liveRing":true""").toByteArray()).liveRing)
    }
}
