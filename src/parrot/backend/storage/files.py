"""Reading a JSON file, and replacing one so that a crash or a full disk never leaves half a file behind."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any:
    """The file's content. Raises FileNotFoundError when there is none and ValueError when it is not JSON."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, data: Any, indent: int | None = None, private: bool = False) -> None:
    """Write next to the file, then swap it in: readers see the old file or the new one, never a part.
    `private` makes it readable by the user's account only (API keys)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=indent, ensure_ascii=False)
    for attempt in range(20):       # Windows briefly locks a new file (antivirus, search indexer): try again
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.025 * (attempt + 1))
    if private:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass   # a file system without permissions (FAT, some network shares): nothing to tighten
