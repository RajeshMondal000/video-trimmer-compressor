"""Display geometry, image adjustments, frames, screenshots, A-B loop, diagnostics."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from desktop_app.services.base import Service

IMAGE = ("brightness", "contrast", "saturation", "gamma", "hue")
CROPS = {"None": None, "16:9": (16, 9), "4:3": (4, 3), "21:9": (21, 9), "1:1": (1, 1)}


class VideoService(Service):
    DEFAULTS = {**{name: 0 for name in IMAGE}, "sharpen": 0.0, "deinterlace": False,
                "screenshot_dir": "", "screenshot_format": "png"}
    GEOMETRY = {"aspect": "no", "zoom": 0.0, "rotate": 0, "crop": "None",
                "hflip": False, "vflip": False}  # session only

    def __init__(self, saved=None) -> None:
        super().__init__(saved)
        self.geometry = dict(self.GEOMETRY)
        self.ab: list[float | None] = [None, None]

    def apply(self) -> None:
        for name in (*IMAGE, "sharpen", "deinterlace"):
            self._set_changed(name, self.state[name])
        g = self.geometry
        self._set_changed("video-aspect-override", g["aspect"])
        self._set_changed("video-zoom", g["zoom"])
        self._set_changed("video-rotate", g["rotate"])
        filters = []
        if CROPS.get(g["crop"]):
            w, h = CROPS[g["crop"]]
            filters.append(f"lavfi=[crop=min(iw\\,ih*{w}/{h}):min(ih\\,iw*{h}/{w})]")
        filters += [name for name in ("hflip", "vflip") if g[name]]
        # Software filters need frames copied back from the hardware decoder.
        self._set_changed("hwdec", "auto-copy" if filters else "auto")
        self._set_changed("vf", ",".join(filters))

    def set(self, key: str, value) -> None:
        (self.geometry if key in self.geometry else self.state)[key] = value
        self.apply()

    def set_aspect(self, text: str) -> None:
        text = text.strip()
        if text.lower() in ("", "original"):
            return self.set("aspect", "no")
        try:
            width, height = (float(part) for part in text.split(":"))
            if not (width > 0 and height > 0):
                raise ValueError
        except ValueError:
            raise ValueError("Enter an aspect ratio like 16:9.") from None
        self.set("aspect", text)

    def zoom(self, step: float) -> None:
        self.set("zoom", max(-2.0, min(3.0, round(self.geometry["zoom"] + step, 2))))

    def rotate(self) -> None:
        self.set("rotate", (self.geometry["rotate"] + 90) % 360)

    def reset(self) -> None:
        for name in (*IMAGE, "sharpen", "deinterlace"):
            self.state[name] = self.DEFAULTS[name]
        self.geometry = dict(self.GEOMETRY)
        self.apply()

    def frame(self, backward: bool = False) -> None:
        self.backend.command("frame-back-step" if backward else "frame-step")

    def mark(self, index: int, position: float) -> None:
        """Set A (0) or B (1). The loop starts once both exist and A < B."""
        other = self.ab[1 - index]
        if other is not None and (position <= other if index else position >= other):
            raise ValueError("Point B must be after point A.")
        self.ab[index] = position
        self._set(f"ab-loop-{'ab'[index]}", position)

    def clear_loop(self) -> None:
        self.ab = [None, None]
        self._set("ab-loop-a", "no")
        self._set("ab-loop-b", "no")

    def screenshot(self, media: Path, position: float) -> Path:
        folder = Path(self.state["screenshot_dir"] or Path.home() / "Pictures")
        folder.mkdir(parents=True, exist_ok=True)
        stamp = str(timedelta(seconds=int(position))).replace(":", "-").zfill(8)
        stem, suffix = f"{Path(media).stem}_{stamp}", self.state["screenshot_format"]
        target, number = folder / f"{stem}.{suffix}", 1
        while target.exists():
            number += 1
            target = folder / f"{stem}_{number}.{suffix}"
        self.backend.command("screenshot-to-file", str(target), "video")
        if not target.is_file():
            raise RuntimeError("No screenshot was written (is a video frame visible?).")
        return target

    def diagnostics(self) -> list[tuple[str, str]]:
        def get(name):
            try:
                return self.backend.get_property(name)
            except Exception:
                return None

        def show(value, unit=""):
            return "n/a" if value in (None, "") else f"{value}{unit}"

        def rate(value):
            return f"{value / 1000:.0f} kb/s" if value else "n/a"

        fps = get("container-fps") or get("estimated-vf-fps")
        cache = get("demuxer-cache-duration")
        return [
            ("Resolution", f"{get('width')} × {get('height')}" if get("width") else "n/a"),
            ("FPS", f"{fps:.3f}" if fps else "n/a"),
            ("Video codec", show(get("video-format"))),
            ("Audio codec", show(get("audio-codec-name"))),
            ("Video bitrate", rate(get("video-bitrate"))),
            ("Audio bitrate", rate(get("audio-bitrate"))),
            ("Hardware decoder", show(get("hwdec-current"))),
            ("Dropped frames (output)", show(get("frame-drop-count"))),
            ("Dropped frames (decoder)", show(get("decoder-frame-drop-count"))),
            ("Buffered", f"{cache:.1f} s" if cache is not None else "n/a"),
        ]
