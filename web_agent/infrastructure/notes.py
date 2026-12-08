"""Content-addressed, atomic cache of material reading notes."""

import json
from pathlib import Path
import re

from .file_io import atomic_write


class FileNotes:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key):
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise ValueError("Invalid notes cache key")
        return self.root / f"{key}.json"

    def get(self, key):
        path = self._path(key)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def put(self, key, value):
        atomic_write(self._path(key), json.dumps(value, ensure_ascii=False).encode("utf-8"))
