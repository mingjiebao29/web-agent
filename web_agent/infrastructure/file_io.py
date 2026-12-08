"""Atomic byte writes shared by file-backed adapters."""

import os
from pathlib import Path
from uuid import uuid4


def atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{uuid4().hex}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
