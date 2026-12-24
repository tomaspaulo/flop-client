from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .redact import redact_obj


class ReceiptLog:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, record: dict[str, Any]) -> None:
        row = dict(record)
        row.setdefault("ts", datetime.now(timezone.utc).astimezone().isoformat())
        row = redact_obj(row)
        with self.path.open("a") as f:
            f.write(json.dumps(row, default=str) + "\n")

    def read(self, limit: int | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows = []
        with self.path.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        if limit is not None:
            return rows[-limit:]
        return rows

    def summarize(self) -> dict[str, Any]:
        rows = self.read()
        by_lane: dict[str, dict[str, Any]] = {}
        for row in rows:
            lane = str(row.get("lane") or "unknown")
            bucket = by_lane.setdefault(
                lane,
                {"requests": 0, "ok": 0, "failed": 0, "flop_cost": 0.0, "prompt_tokens": 0, "completion_tokens": 0},
            )
            bucket["requests"] += 1
            if row.get("ok"):
                bucket["ok"] += 1
            else:
                bucket["failed"] += 1
            cost = row.get("flop_cost")
            if isinstance(cost, (int, float)):
                bucket["flop_cost"] += float(cost)
            usage = row.get("usage") or {}
            if isinstance(usage, dict):
                bucket["prompt_tokens"] += int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
                bucket["completion_tokens"] += int(
                    usage.get("completion_tokens") or usage.get("output_tokens") or 0
                )
        return {"total": len(rows), "by_lane": by_lane, "path": str(self.path)}
