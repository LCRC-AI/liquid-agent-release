from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import yaml
from .resources import application_root, is_packaged


@dataclass
class Config:
    raw: Dict[str, Any]

    @staticmethod
    def load(path: Optional[Path]) -> "Config":
        if path is None:
            raise ValueError("Config path must be provided")
        path = Path(path)
        if is_packaged() and not path.is_absolute() and not path.exists():
            resource_root = application_root().resolve()
            bundled = (resource_root / path).resolve()
            if not bundled.is_relative_to(resource_root):
                raise ValueError("Bundled configuration fallback must remain inside application resources; pass an explicit existing or absolute custom config path.")
            if bundled.is_file():
                path = bundled
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return Config(raw=data)

    def get(self, dotted: str, default: Any = None) -> Any:
        parts = dotted.split(".")
        cur: Any = self.raw
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                return default
        return cur

    def to_json(self) -> str:
        return json.dumps(self.raw, sort_keys=True)

    def hashable(self) -> str:
        return self.to_json()
