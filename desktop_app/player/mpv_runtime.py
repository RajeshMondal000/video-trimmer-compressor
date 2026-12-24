"""Locate and load the native libmpv runtime (DLL search, MPV_HOME, locale)."""
from __future__ import annotations

import locale
import os
from pathlib import Path
from typing import Any

from desktop_app.runtime import FROZEN, bundle_root

DLL_NAMES = ("libmpv-2.dll", "mpv-2.dll", "mpv-1.dll")

# The handles must stay referenced, or Windows drops the DLL search directory.
_dll_handles: list[Any] = []
_configured_dirs: set[str] = set()


def _candidates() -> list[Path]:
    root = bundle_root()
    # The installed app always uses its own copy first; MPV_HOME is for development.
    found = [root / "resources" / "mpv"] if FROZEN else []
    configured = os.environ.get("MPV_HOME", "").strip().strip('"')
    if configured:
        found.append(Path(configured).expanduser())
    found += [
        root / "resources" / "mpv",
        root / "runtime" / "mpv",
        root / "libmpv-player-prototype" / "runtime",
        Path(r"C:\tools\libmpv"),
    ]
    return found


def configure_libmpv_runtime() -> Path | None:
    """Add the first directory containing libmpv to the DLL search path (once)."""
    for folder in _candidates():
        if not any((folder / name).is_file() for name in DLL_NAMES):
            continue
        folder = folder.resolve()
        text = str(folder)
        if text not in _configured_dirs:
            os.environ["PATH"] = text + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                try:
                    _dll_handles.append(os.add_dll_directory(text))
                except OSError:
                    pass
            _configured_dirs.add(text)
        return folder
    return None


def require_c_numeric_locale() -> None:
    """libmpv requires LC_NUMERIC=C; call right before creating an instance."""
    locale.setlocale(locale.LC_NUMERIC, "C")


def load_mpv_module():
    """Import python-mpv only after the DLL search path is configured."""
    runtime = configure_libmpv_runtime()
    require_c_numeric_locale()
    try:
        import mpv  # type: ignore
    except Exception as exc:  # OSError when the DLL is missing
        where = f"Runtime folder: {runtime}" if runtime else "No folder containing libmpv was found."
        raise RuntimeError(
            "Could not load python-mpv/libmpv. Install desktop_requirements.txt and set "
            f"MPV_HOME to the folder containing libmpv-2.dll.\n{where}\n\nUnderlying error: {exc}"
        ) from exc
    return mpv
