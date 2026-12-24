"""Subtitle loading, delay, appearance and per-file track memory."""
from __future__ import annotations

from pathlib import Path

from desktop_app.services.base import Service

FORMATS = {".srt", ".ass", ".ssa", ".vtt", ".sup", ".idx"}


class SubtitleService(Service):
    DEFAULTS = {
        "sub-font": "sans-serif", "sub-font-size": 55, "sub-color": "#FFFFFFFF",
        "sub-border-color": "#FF000000", "sub-border-size": 3.0,
        "sub-shadow-offset": 0.0, "sub-shadow-color": "#80000000",
        "sub-back-color": "#00000000", "sub-pos": 100, "sub-margin-x": 25,
        "sub-margin-y": 22, "sub-align-y": "bottom", "sub-scale": 1.0,
        "sub-ass-override": "scale",  # "force" also restyles ASS/SSA
    }

    def __init__(self, saved=None) -> None:
        super().__init__(saved)
        self.delay = 0.0
        self.off = False  # "subtitles off" lasts for the session
        self._memory: dict[Path, dict] = {}

    def apply(self) -> None:
        for name, value in self.state.items():
            self._set(name, value)
        # Newer mpv only draws sub-back-color with a box border style.
        opaque = not self.state["sub-back-color"].startswith("#00")
        self._set("sub-border-style", "background-box" if opaque else "outline-and-shadow")

    def set(self, name: str, value) -> None:
        if name in self.state:
            self.state[name] = value
            self.apply()

    def reset(self) -> None:
        self.state = dict(self.DEFAULTS)
        self.apply()

    def shift(self, seconds: float) -> None:
        self.set_delay(self.delay + seconds)

    def set_delay(self, seconds: float) -> None:
        self.delay = round(seconds, 1)
        self._set("sub-delay", self.delay)

    def memory(self, media: Path) -> dict:
        return self._memory.setdefault(
            media, {"sub": [], "audio": [], "sid": None, "aid": None, "delay": 0.0})

    def add_file(self, media: Path, path: str | Path, kind: str = "sub") -> None:
        """Load an external subtitle (or audio) file and remember it."""
        path = Path(path).expanduser().resolve()
        label = "Subtitle" if kind == "sub" else "Audio"
        if not path.is_file():
            raise ValueError(f"{label} file does not exist: {path}")
        if kind == "sub" and path.suffix.lower() not in FORMATS:
            raise ValueError(f"Unsupported subtitle format: {path.name}")
        try:
            self.backend.command(f"{kind}-add", str(path), "select")
        except Exception as exc:
            raise ValueError(f"{label} file is invalid or unsupported: {path.name}") from exc
        if path not in self.memory(media)[kind]:
            self.memory(media)[kind].append(path)

    def remove_track(self, media: Path, track: dict) -> None:
        kind = "sub" if track.get("type") == "sub" else "audio"
        self.backend.command(f"{kind}-remove", track["id"])
        removed = Path(track.get("external-filename") or "").resolve()
        entry = self.memory(media)
        entry[kind] = [p for p in entry[kind] if p != removed]
        entry["sid" if kind == "sub" else "aid"] = None

    def select(self, media: Path, key: str, track_id) -> None:
        self._set(key, track_id)
        if key == "sid":
            self.off = track_id == "no"
            if self.off:
                return
        self.memory(media)[key] = track_id

    def prepare(self, media: Path) -> None:
        """Before opening: stop the previous file's track choice carrying over."""
        self._set("sid", "no" if self.off else "auto")
        self._set("aid", "auto")
        self.set_delay(self.memory(media)["delay"])

    def remember_delay(self, media: Path) -> None:
        self.memory(media)["delay"] = self.delay

    def restore(self, media: Path) -> list[str]:
        """After loading: re-add external files and reselect tracks."""
        entry, errors = self.memory(media), []
        for kind in ("sub", "audio"):
            for path in list(entry[kind]):
                try:
                    self.add_file(media, path, kind)
                except ValueError as exc:
                    entry[kind].remove(path)
                    errors.append(str(exc))
        if entry["aid"] is not None:
            self._set("aid", entry["aid"])
        if self.off:
            self._set("sid", "no")
        elif entry["sid"] is not None:
            self._set("sid", entry["sid"])
        return errors
