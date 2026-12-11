"""Application preferences (defaults for new labels), stored as JSON in the user's config folder."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields

from .model import DATA_COMMENT


def config_path() -> str:
    base = os.environ.get("GINLAY_CONFIG") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "ginlay")
    return os.path.join(base, "preferences.json")


@dataclass
class Prefs:
    initials: str = ""                    # printed on the spine tag of every label
    show_comment: bool = True              # comment line on new labels
    comment: str = DATA_COMMENT            # its text

    @classmethod
    def load(cls) -> "Prefs":
        try:
            with open(config_path(), encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return cls()
        known = {f.name: f for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known and isinstance(v, type(getattr(cls(), k)))})

    def save(self) -> None:
        path = config_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(asdict(self), fh, indent=2, ensure_ascii=False)
        except OSError:
            pass  # preferences are a convenience; never fail the app over them
