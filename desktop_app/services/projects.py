"""Three saved editor projects in one JSON file."""
from __future__ import annotations

import json
import os
from pathlib import Path

SLOTS = 3


def load_slots(path: Path) -> list[dict | None]:
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        slots = [s if isinstance(s, dict) and s.get("clips") else None for s in saved][:SLOTS]
    except FileNotFoundError:
        slots = []
    except (OSError, ValueError, TypeError):
        try:  # keep the damaged file for recovery
            os.replace(path, f"{path}.bak")
        except OSError:
            pass
        slots = []
    return slots + [None] * (SLOTS - len(slots))


def save_slot(path: Path, slot: int, project: dict | None) -> None:
    """Store (or with None, delete) one project without risking the other two."""
    path = Path(path)
    slots = load_slots(path)
    slots[slot] = project
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(slots, indent=1), encoding="utf-8")
    os.replace(temporary, path)
