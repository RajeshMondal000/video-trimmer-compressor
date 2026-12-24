"""Audio delay, output device, equalizer and filters."""
from __future__ import annotations

from desktop_app.services.base import Service

BANDS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
PRESETS = {
    "Flat": [0] * 10,
    "Bass Boost": [7, 6, 5, 3, 1, 0, 0, 0, 0, 0],
    "Treble Boost": [0, 0, 0, 0, 0, 1, 3, 5, 6, 7],
    "Classical": [4, 3, 2, 1, -1, -1, 0, 2, 3, 4],
    "Rock": [5, 4, 3, 1, -1, -1, 1, 3, 4, 5],
    "Pop": [-1, 0, 2, 4, 5, 4, 2, 0, -1, -1],
    "Jazz": [3, 2, 1, 2, -1, -1, 0, 1, 2, 3],
    "Voice": [-4, -3, -2, 1, 4, 5, 4, 2, 0, -2],
}


class AudioService(Service):
    DEFAULTS = {
        "enabled": False, "preset": "Flat", "gains": [0] * 10, "normalize": False,
        "audio-device": "auto", "audio-channels": "auto-safe", "replaygain": "no",
        "audio-pitch-correction": True,
    }

    def __init__(self, saved=None) -> None:
        super().__init__(saved)
        gains = self.state["gains"]
        if len(gains) != 10 or not all(isinstance(g, (int, float)) for g in gains):
            gains = [0] * 10
        self.state["gains"] = list(gains)
        self.delay = 0.0

    def devices(self) -> list[tuple[str, str]]:
        try:
            found = self.backend.get_property("audio-device-list") or []
            return [(d["name"], d.get("description") or d["name"]) for d in found]
        except Exception:
            return [("auto", "Autoselect device")]

    def filter_chain(self) -> str:
        parts = []
        gains = self.state["gains"]
        if self.state["enabled"] and any(gains):
            if max(gains) > 0:
                parts.append(f"volume=-{max(gains)}dB")  # headroom against clipping
            parts += [f"equalizer=f={band}:t=o:w=1:g={gain}"
                      for band, gain in zip(BANDS, gains) if gain]
        if self.state["normalize"]:
            parts.append("dynaudnorm")
        return f"lavfi=[{','.join(parts)}]" if parts else ""

    def apply(self) -> None:
        names = [name for name, _ in self.devices()]
        device = self.state["audio-device"]
        # A disconnected device falls back without forgetting the preference.
        self._set_changed("audio-device", device if device in names else "auto")
        for name in ("audio-channels", "replaygain", "audio-pitch-correction"):
            self._set_changed(name, self.state[name])
        self._set_changed("af", self.filter_chain())

    def set(self, key: str, value) -> None:
        self.state[key] = value
        self.apply()

    def set_gain(self, band: int, gain: int) -> None:
        self.state["gains"][band] = max(-12, min(12, gain))
        self.state["preset"] = "Custom"
        self._set_changed("af", self.filter_chain())

    def set_preset(self, name: str) -> None:
        if name in PRESETS:
            self.state["gains"] = list(PRESETS[name])
        self.state["preset"] = name
        self._set_changed("af", self.filter_chain())

    def shift(self, seconds: float) -> None:
        self.set_delay(self.delay + seconds)

    def set_delay(self, seconds: float) -> None:
        self.delay = round(seconds, 2)
        self._set("audio-delay", self.delay)

    def reset_equalizer(self) -> None:
        self.set_preset("Flat")
