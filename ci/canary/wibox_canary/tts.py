"""CI only: a text to speech provider that needs no internet. "Speaks" a tone, 0.12 s per character (1 to 10 s), as a
16-bit 22 kHz WAV, so the canary goes through Home Assistant's real text to speech path (engine "wibox_canary")."""

from __future__ import annotations

import io
import math
import struct
import wave

from homeassistant.components.tts import Provider


def get_engine(hass, config, discovery_info=None):
    return CanaryProvider()


class CanaryProvider(Provider):
    name = "wibox_canary"

    @property
    def default_language(self) -> str:
        return "es"

    @property
    def supported_languages(self) -> list[str]:
        return ["es", "en", "ca"]

    def get_tts_audio(self, message, language, options):
        rate = 22050
        frames = int(rate * min(10.0, max(1.0, 0.12 * len(message))))
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(frames)))
        return "wav", out.getvalue()
