from __future__ import annotations

import json
from functools import lru_cache

from .config import DATA_DIR


@lru_cache(maxsize=1)
def oblast_rings() -> list[list[list[float]]]:
    b = json.loads((DATA_DIR / "oblast_boundary.json").read_text(encoding="utf-8"))
    return b["outer"] + b["inner"]
