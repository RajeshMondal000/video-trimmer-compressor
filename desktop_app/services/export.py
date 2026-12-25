"""FFmpeg processing for the native editor (no Qt, no web server)."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from desktop_app.runtime import find_tool

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class MediaInfo:
    path: str
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    audio_kbps: int = 128
    details: tuple = ()      # (section, ((label, value), ...))


def describe(data: dict) -> tuple:
    """Readable facts from ffprobe output; unknown values are left out."""
    def rows(*pairs):
        return tuple((k, str(v)) for k, v in pairs if v not in (None, "", "unknown", "N/A", "0/0"))

    def rate(value):
        return f"{int(value) / 1000:,.0f} kb/s" if str(value).isdigit() else None

    box = data.get("format", {})
    sections = [("File", rows(("Format", box.get("format_long_name")),
                              ("Overall bitrate", rate(box.get("bit_rate")))))]
    for s in data.get("streams", []):
        kind, tags = s.get("codec_type"), s.get("tags", {})
        if s.get("disposition", {}).get("attached_pic"):
            continue
        common = [("Codec", s.get("codec_long_name") or s.get("codec_name")),
                  ("Profile", s.get("profile")), ("Bitrate", rate(s.get("bit_rate"))),
                  ("Language", tags.get("language")), ("Title", tags.get("title"))]
        if kind == "video":
            common += [("Resolution", f"{s.get('width')}×{s.get('height')}"),
                       ("Aspect ratio", s.get("display_aspect_ratio")),
                       ("Frame rate", s.get("avg_frame_rate")),
                       ("Pixel format", s.get("pix_fmt")), ("Color space", s.get("color_space")),
                       ("Frames", s.get("nb_frames"))]
        elif kind == "audio":
            common += [("Sample rate", f"{s['sample_rate']} Hz" if s.get("sample_rate") else None),
                       ("Channels", s.get("channels")), ("Layout", s.get("channel_layout"))]
        sections.append((f"{str(kind).title()} stream {s.get('index', '')}", rows(*common)))
    return tuple(sections)


def estimate_mb(ratio_mb, codec, mode, value, height, source_height) -> float:
    """Rough output size, using the factors of the original web editor."""
    if mode == "copy":
        return ratio_mb
    if mode == "size":
        return float(value)
    factor = {"libx265": 0.6, "libvpx-vp9": 0.6, "libaom-av1": 0.5, "libvpx": 1.15,
              "prores_ks": 6.0, "dnxhd": 4.5}.get(codec, 1.0)
    if height:
        factor *= max(0.2, min(1.5, height / source_height))
    quality = value / 100 if mode == "quality" else 0.5 ** ((value - 22) / 6)
    return ratio_mb * factor * max(0.1, min(2.0, quality))


@dataclass
class Settings:
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    crf: int = 23
    height: int = 0          # 0 = same as the first clip
    audio_kbps: int = 128
    target_mb: float = 0.0
    mode: str = "crf"        # crf | copy | size


def _tool(name: str) -> str:
    path = find_tool(name)
    if not path:
        raise RuntimeError(f"{name} was not found.")
    return path


def probe(path) -> MediaInfo:
    result = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams",
         "-show_format", str(path)], capture_output=True, text=True, stdin=subprocess.DEVNULL,
        encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=60)
    data = json.loads(result.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    duration = float(data.get("format", {}).get("duration") or 0)
    if not video or duration <= 0:
        raise ValueError(f"{Path(path).name} is not a readable video.")
    width, height = video["width"], video["height"]
    turn = next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d),
                video.get("tags", {}).get("rotate", 0))
    if abs(int(float(turn))) % 180 == 90:
        width, height = height, width
    top, _, bottom = video.get("avg_frame_rate", "0/0").partition("/")
    fps = float(top) / float(bottom) if float(bottom or 0) else 0
    rate = next((int(s["bit_rate"]) // 1000 for s in streams
                 if s.get("codec_type") == "audio" and s.get("bit_rate", "").isdigit()), 128)
    return MediaInfo(str(path), duration, width, height, fps if 0 < fps <= 240 else 30,
                     any(s.get("codec_type") == "audio" for s in streams), max(32, min(512, rate)), describe(data))


def kept_segments(duration: float, ranges, mode: str = "cut") -> list[tuple[float, float]]:
    """Turn marked ranges into the parts that will be exported."""
    merged: list[list[float]] = []
    for start, end in sorted(ranges):
        start, end = max(0.0, start), min(duration, end)
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    if not merged:
        return [(0.0, duration)]
    if mode == "cut":
        edges = [0.0, *(x for pair in merged for x in pair), duration]
        merged = [list(edges[i:i + 2]) for i in range(0, len(edges), 2)]
    return [(a, b) for a, b in merged if b - a > 0.05]


UNSUPPORTED = {  # codecs FFmpeg cannot write into the container
    "mp4": {"libvpx", "prores_ks", "dnxhd"},
    "mov": {"libvpx", "libvpx-vp9", "libaom-av1", "libopus", "flac"},
}


def build_command(clips, settings: Settings, output) -> tuple[list[str], float]:
    """clips: [(MediaInfo, [(start, end), ...])]. Returns (command, output seconds)."""
    parts = [(info, a, b - a) for info, segments in clips for a, b in segments]
    if not parts:
        raise ValueError("Everything is cut out. Nothing to export.")
    first = parts[0][0]
    container = Path(output).suffix.lower().lstrip(".")
    if settings.mode == "copy":  # no re-encode: cuts land on keyframes
        if len({(i.width, i.height, round(i.fps, 2), i.has_audio) for i, _ in clips}) > 1:
            raise ValueError("These videos differ in size, frame rate or audio, so they cannot "
                             "be merged in Copy mode. Choose Quality, Size or CRF instead.")
        listing = Path(f"{output}.txt")
        listing.write_text("".join(
            "file '{}'\ninpoint {:.3f}\noutpoint {:.3f}\n".format(
                Path(i.path).resolve().as_posix().replace("'", "'\\''"), a, a + n)
            for i, a, n in parts), encoding="utf-8")
        return ([_tool("ffmpeg"), "-y", "-v", "error", "-nostats", "-progress", "pipe:1",
                 "-f", "concat", "-safe", "0", "-i", str(listing), "-map", "0:v:0",
                 "-map", "0:a?", "-c", "copy", str(output)], sum(n for _, _, n in parts))
    height = settings.height or first.height
    height -= height % 2
    width = round(first.width * height / first.height / 2) * 2
    total = sum(length for _, _, length in parts)
    audio = any(info.has_audio for info, _, _ in parts)
    command = [_tool("ffmpeg"), "-y", "-v", "error", "-nostats", "-progress", "pipe:1"]
    filters, pads = [], ""
    for i, (info, start, length) in enumerate(parts):
        command += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", info.path]
        filters.append(
            f"[{i}:v:0]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={first.fps:.3f},"
            f"format=yuv420p[v{i}]")
        pads += f"[v{i}]"
        if audio:
            source = (f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,apad,"
                      if info.has_audio else "anullsrc=r=48000:cl=stereo,")
            filters.append(f"{source}atrim=duration={length:.3f}[a{i}]")
            pads += f"[a{i}]"
    filters.append(f"{pads}concat=n={len(parts)}:v=1:a={int(audio)}[v]" + ("[a]" if audio else ""))
    webm = Path(output).suffix.lower() == ".webm"
    video, sound = settings.video_codec, settings.audio_codec
    if webm:
        video = video if video in ("libvpx", "libvpx-vp9", "libaom-av1") else "libvpx-vp9"
        sound = sound if sound in ("libopus", "libvorbis") else "libopus"
    bad = UNSUPPORTED.get(container, set()) & ({video, sound} if audio else {video})
    if bad:
        names = ", ".join(sorted(n.removeprefix("lib").removesuffix("_ks") for n in bad))
        raise ValueError(f"{container.upper()} cannot hold {names}. Choose MKV or another codec.")
    command += ["-filter_complex", ";".join(filters), "-map", "[v]", "-c:v", video]
    if video == "prores_ks":
        command += ["-profile:v", "3", "-pix_fmt", "yuv422p10le"]
    elif video == "dnxhd":
        command += ["-profile:v", "dnxhr_lb"]
    elif settings.mode == "size":
        spare = settings.audio_kbps if audio else 0
        rate = max(50, int(settings.target_mb * 8192 / total - spare))
        command += ["-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate * 2}k"]
    else:
        command += ["-crf", str(max(4, settings.crf) if video == "libvpx" else settings.crf)]
        if video in ("libvpx", "libvpx-vp9", "libaom-av1"):
            command += ["-b:v", "2M" if video == "libvpx" else "0"]
    if video == "libaom-av1":
        command += ["-cpu-used", "4"]
    if audio:
        command += ["-map", "[a]", "-c:a", sound]
        if sound != "flac":
            command += ["-b:a", f"{settings.audio_kbps}k"]
    return command + [str(output)], total
