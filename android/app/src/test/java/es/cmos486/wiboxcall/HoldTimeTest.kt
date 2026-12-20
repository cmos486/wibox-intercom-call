package es.cmos486.wiboxcall

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HoldTimeTest {
    @Test fun defaultIsOneSecond() = assertEquals(1000L, HoldTime.millis(HoldTime.DEFAULT))

    @Test fun valuesStayInHalfToTwoSeconds() {
        assertEquals(0.5f, HoldTime.clamp(0.1f), 1e-4f)
        assertEquals(2.0f, HoldTime.clamp(5f), 1e-4f)
        assertEquals(1.3f, HoldTime.clamp(1.27f), 1e-4f)
        assertEquals(1.0f, HoldTime.clamp(Float.NaN), 1e-4f)
        assertEquals(500L, HoldTime.millis(0f))
        assertEquals(2000L, HoldTime.millis(9f))
    }

    @Test fun aShortTapIsNotAConfirmation() {
        val hold = HoldTime.millis(1.0f)
        assertFalse(HoldTime.confirmed(120, hold))
        assertFalse(HoldTime.confirmed(999, hold))
        assertTrue(HoldTime.confirmed(1000, hold))
    }

    @Test fun theFillRunsBackQuicklyButVisibly() {
        assertEquals(150L, HoldTime.unwindMillis(0f))
        assertEquals(400L, HoldTime.unwindMillis(1f))
        assertTrue(HoldTime.unwindMillis(0.3f) in 150L..400L)
    }

    @Test fun sliderStepsCoverTheRange() {
        assertEquals(15, HoldTime.STEPS)
        assertEquals(0.5f, HoldTime.fromStep(0), 1e-4f)
        assertEquals(2.0f, HoldTime.fromStep(15), 1e-4f)
        assertEquals(5, HoldTime.toStep(1.0f))
        for (i in 0..15) assertEquals(i, HoldTime.toStep(HoldTime.fromStep(i)))
    }
}
