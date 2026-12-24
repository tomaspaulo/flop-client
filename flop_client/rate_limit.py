from __future__ import annotations

import json
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore


class InferenceRateLimiter:
    """Process-shared sliding window for the 20 inference requests / minute cap."""

    def __init__(self, path: Path, per_min: int):
        self.path = path
        self.per_min = per_min
        path.parent.mkdir(parents=True, exist_ok=True)

    def wait_and_acquire(self) -> float:
        """Block until a slot is free. Returns seconds waited."""
        waited = 0.0
        while True:
            delay = self._try_acquire()
            if delay <= 0:
                return waited
            time.sleep(delay)
            waited += delay

    def _try_acquire(self) -> float:
        now = time.time()
        window = 60.0
        self.path.touch(exist_ok=True)
        with self.path.open("r+") as f:
            if fcntl is not None:
                fcntl.flock(f, fcntl.LOCK_EX)
            try:
                raw = f.read()
                stamps: list[float] = []
                if raw.strip():
                    try:
                        data = json.loads(raw)
                        stamps = [float(x) for x in data.get("stamps", [])]
                    except (json.JSONDecodeError, TypeError, ValueError):
                        stamps = []
                stamps = [s for s in stamps if now - s < window]
                if len(stamps) >= self.per_min:
                    return max(0.05, window - (now - stamps[0]) + 0.05)
                stamps.append(now)
                f.seek(0)
                f.truncate()
                json.dump({"stamps": stamps}, f)
                return 0.0
            finally:
                if fcntl is not None:
                    fcntl.flock(f, fcntl.LOCK_UN)
