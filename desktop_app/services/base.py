"""Shared state handling and JSON persistence.

A backend provides set_property(name, value), get_property(name) and command(*args).
"""
from __future__ import annotations

import json
from pathlib import Path


class Service:
    DEFAULTS: dict = {}

    def __init__(self, saved: dict | None = None) -> None:
        self.backend = None
        self.state = dict(self.DEFAULTS)
        for key, value in (saved or {}).items():
            default = self.DEFAULTS.get(key)
            if key in self.state and (type(value) is type(default) or
                                      (type(default) is float and type(value) is int)):
                self.state[key] = value
        self.unsupported: set[str] = set()
        self._applied: dict[str, object] = {}

    def attach(self, backend) -> None:
        self.backend = backend
        self._applied.clear()
        self.apply()

    def _set(self, name: str, value) -> bool:
        """Set an mpv property; remember (rather than raise) unsupported ones."""
        if self.backend is None:
            return False
        try:
            self.backend.set_property(name, value)
            self.unsupported.discard(name)
            return True
        except Exception:
            self.unsupported.add(name)
            return False

    def _set_changed(self, name: str, value) -> None:
        if name not in self._applied or self._applied[name] != value:
            if self._set(name, value):
                self._applied[name] = value

    def apply(self) -> None:
        raise NotImplementedError


def load_settings(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
