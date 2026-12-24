"""Where bundled tools and writable data live, in development and in the EXE."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)


def bundle_root() -> Path:
    """Folder holding read-only application files (_internal when frozen)."""
    if FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    """Writable per-user folder, never inside the installation directory."""
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share"
    return Path(base) / "VideoTrimmerCompressor"


def find_tool(name: str) -> str | None:
    """Bundled ffmpeg/ffprobe first, then PATH, then C:\\ffmpeg."""
    exe = f"{name}.exe" if os.name == "nt" else name
    bundled = bundle_root() / "resources" / "ffmpeg" / "bin" / exe
    if bundled.is_file():
        return str(bundled)
    found = shutil.which(name)
    if found:
        return found
    fallback = Path("C:/ffmpeg/bin") / f"{name}.exe"
    return str(fallback) if fallback.is_file() else None
