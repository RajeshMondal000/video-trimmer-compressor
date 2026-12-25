"""Collect FFmpeg and libmpv into resources/, build the EXE, then self-test it."""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def fail(message):
    raise SystemExit(f"\nBUILD FAILED: {message}")


def collect_ffmpeg():
    target = ROOT / "resources" / "ffmpeg" / "bin"
    found = os.environ.get("FFMPEG_DIR")
    complete = (target / "ffmpeg.exe").is_file() and (target / "ffprobe.exe").is_file()
    if complete and not found and not shutil.which("ffmpeg"):
        return  # nothing to refresh from
    exe = Path(found) / "ffmpeg.exe" if found else shutil.which("ffmpeg")
    if not exe or not Path(exe).is_file():
        fail("ffmpeg not found. Set FFMPEG_DIR to the folder containing ffmpeg.exe.")
    source = Path(exe).resolve().parent  # follows winget links
    dlls = list(source.glob("*.dll"))
    # Package-manager shims are tiny launchers that break once copied.
    if (source / "ffmpeg.exe").stat().st_size < 5_000_000 and not list(source.glob("avcodec*.dll")):
        fail(f"{source} holds a shim, not FFmpeg. Set FFMPEG_DIR to the real bin folder.")
    shutil.rmtree(target, ignore_errors=True)  # never mix two builds
    target.mkdir(parents=True)
    for file in [source / "ffmpeg.exe", source / "ffprobe.exe", *dlls]:
        shutil.copy2(file, target / file.name)


def collect_mpv():
    target = ROOT / "resources" / "mpv"
    names = ("libmpv-2.dll", "mpv-2.dll", "mpv-1.dll")
    source = Path(os.environ.get("MPV_HOME", r"C:\tools\libmpv").strip('"'))
    if not any((source / n).is_file() for n in names):
        if any((target / n).is_file() for n in names):
            return
        fail(f"libmpv DLL not found in {source}. Set MPV_HOME.")
    if source.resolve() == target.resolve():
        return
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    for file in source.glob("*.dll"):
        shutil.copy2(file, target / file.name)


def record_versions(folder):
    """Write down exactly what went into this build."""
    ffmpeg = subprocess.run([ROOT / "resources" / "ffmpeg" / "bin" / "ffmpeg.exe", "-version"],
                            capture_output=True, text=True, check=True).stdout
    packages = subprocess.run([sys.executable, "-m", "pip", "freeze"],
                              capture_output=True, text=True, check=True).stdout
    dlls = "".join(f"{f.name}  sha256={hashlib.sha256(f.read_bytes()).hexdigest()}\n"
                   for f in sorted((ROOT / "resources" / "mpv").glob("*.dll")))
    (folder / "build-info.txt").write_text(
        f"Python {sys.version}\n\n{ffmpeg}\n{dlls}\n{packages}", encoding="utf-8")
    shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.md", folder)


def main():
    if os.name != "nt":
        fail("Run this on Windows.")
    collect_ffmpeg()
    collect_mpv()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "VideoTrimmerCompressor.spec"], cwd=ROOT, check=True)
    exe = ROOT / "dist" / "VideoTrimmerCompressor" / "VideoTrimmerCompressor.exe"
    if subprocess.run([exe, "--self-test"], timeout=120).returncode:
        fail(r"self-test failed. See %LOCALAPPDATA%\VideoTrimmerCompressor\app.log")
    record_versions(exe.parent)
    print(f"\nBuilt and self-tested: {exe}")


if __name__ == "__main__":
    main()
