# Video Trimmer & Compressor

Windows desktop video player (libmpv) and editor (FFmpeg): trim, cut, merge, batch and compress.

## Build the EXE
1. Install Python 3.13 and FFmpeg, and put `libmpv-2.dll` in `C:\tools\libmpv`.
2. Run `build_exe.cmd`.

The app is created in `dist\VideoTrimmerCompressor\`. Share that whole folder.
If tools are elsewhere, set `FFMPEG_DIR` or `MPV_HOME` first.
An optional `assets\icon.ico` becomes the EXE icon.

## Run from source
`run_desktop.cmd`

Errors are logged to `%LOCALAPPDATA%\VideoTrimmerCompressor\app.log`.
