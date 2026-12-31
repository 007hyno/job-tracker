from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Iterable


def load_state(path: Path) -> tuple[set[str], str | None]:
    """Load only hashed job IDs and last-run timestamp from state.json."""
    if not path.exists():
        return set(), None
    raw = json.loads(path.read_text(encoding="utf-8"))
    hashes = {str(h) for h in raw.get("seen_hashes", []) if isinstance(h, str) and len(h) == 64}
    last_run = raw.get("last_run")
    return hashes, str(last_run) if last_run else None


def save_state(path: Path, seen_hashes: Iterable[str], run_time: datetime | None = None) -> None:
    """Persist only sorted SHA-256 job hashes and the UTC ISO last-run timestamp."""
    ts = (run_time or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    payload = {
        "last_run": ts,
        "seen_hashes": sorted({h for h in seen_hashes if isinstance(h, str) and len(h) == 64}),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
