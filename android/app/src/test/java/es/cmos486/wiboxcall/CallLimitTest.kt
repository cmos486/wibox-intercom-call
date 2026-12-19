package es.cmos486.wiboxcall

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CallLimitTest {
    @Test fun warnsTenSecondsBeforeAndEndsAtTheLimit() {
        assertEquals(CallLimit.State.RUNNING, CallLimit.state(169, 180))
        assertEquals(CallLimit.State.WARNING, CallLimit.state(170, 180))
        assertEquals(10L, CallLimit.left(170, 180))
        assertEquals(CallLimit.State.WARNING, CallLimit.state(179, 180))
        assertEquals(CallLimit.State.OVER, CallLimit.state(180, 180))
        assertEquals(0L, CallLimit.left(200, 180))
    }

    @Test fun theLimitFromHomeAssistantIsKeptInRange() {
        assertEquals(150, CallLimit.clamp(0))  // an older package without "maxCall"
        assertEquals(30, CallLimit.clamp(5))
        assertEquals(600, CallLimit.clamp(9999))
        assertEquals(90, CallLimit.clamp(90))
    }

    @Test fun thePackageCarriesTheLimit() {
        val json = """{"doorbell":"d","name":"Door","maxCall":90}""".toByteArray()
        assertEquals(90, CameraConfig.fromPackageJson(json).maxCall)
        assertEquals(150, CameraConfig.fromPackageJson("""{"doorbell":"d","name":"Door"}""".toByteArray()).maxCall)
    }

    @Test fun onlyARecentProbeCounts() {
        assertTrue(OpenTest.fresh(1000, 1060))
        assertFalse(OpenTest.fresh(1000, 1200))
        assertFalse(OpenTest.fresh(1300, 1000))
    }
}
