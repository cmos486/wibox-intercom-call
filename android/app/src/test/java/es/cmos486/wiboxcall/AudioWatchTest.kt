package es.cmos486.wiboxcall

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AudioWatchTest {
    private fun stats(frames: Long, audioBytes: Long) =
        WebRtcSession.Stats("connected", "connected", true, true, frames, audioBytes, 0, -1.0, "audio/PCMA", 40)

    @Test fun videoWithoutAudioBytesAfterTheGraceIsSilent() {
        assertTrue(AudioWatch.silent(stats(frames = 150, audioBytes = 0), 6000))
        assertTrue(AudioWatch.silent(stats(frames = 150, audioBytes = -1), 9000))  // no inbound audio in the stats at all
    }

    @Test fun notSilentTooEarlyWithAudioOrWithoutVideo() {
        assertFalse(AudioWatch.silent(stats(frames = 150, audioBytes = 0), 5000))  // still within the grace
        assertFalse(AudioWatch.silent(stats(frames = 150, audioBytes = 4800), 8000))  // audio arrives
        assertFalse(AudioWatch.silent(stats(frames = 0, audioBytes = 0), 8000))  // nothing at all: the connection's problem
    }

    @Test fun theDiagnosticsLineHasTheCounters() {
        val line = stats(frames = 42, audioBytes = 1234).line()
        assertTrue(line.contains("frames=42") && line.contains("audioBytes=1234") && line.contains("tracks=VA") && line.contains("codec=audio/PCMA"))
    }
}
