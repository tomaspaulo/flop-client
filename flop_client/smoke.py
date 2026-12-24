from __future__ import annotations

import json
import sys
import time

from .client import Client
from .config import Config


def run_smoke() -> int:
    """A few small live calls on the free lane, plus a dry-run earn quote. No spend."""
    results = []
    failed = 0
    cfg = Config.from_env()

    def log(name: str, payload: dict, ok: bool) -> None:
        nonlocal failed
        results.append({"name": name, "ok": ok, **payload})
        status = "ok" if ok else "FAIL"
        print(f"[{status}] {name}: {json.dumps(payload, default=str)[:500]}")
        if not ok:
            failed += 1

    with Client(cfg) as c:
        t0 = time.perf_counter()
        try:
            q = c.quota()["free"]
            log(
                "quota",
                {
                    "remaining_quota": q.get("remaining_quota"),
                    "enabled": q.get("enabled"),
                    "credential": q.get("credential"),
                    "elapsed_s": round(time.perf_counter() - t0, 3),
                },
                ok=bool(q.get("enabled") and q.get("remaining_quota") is not None),
            )
        except Exception as exc:
            log("quota", {"error": str(exc)}, ok=False)

        t0 = time.perf_counter()
        try:
            models = c.catalog.list_models(refresh=True)
            ids = [m["id"] for m in models]
            qwen = next((m for m in models if m["id"] == "qwen/qwen3-8b"), None)
            log(
                "catalog",
                {
                    "count": len(models),
                    "ids": ids,
                    "qwen3-8b_miners": (qwen or {}).get("miner_count"),
                    "qwen3-8b_flop_per_completion_token": (qwen or {}).get("flop_per_completion_token"),
                    "elapsed_s": round(time.perf_counter() - t0, 3),
                },
                ok=len(models) >= 1 and "qwen/qwen3-8b" in ids,
            )
        except Exception as exc:
            log("catalog", {"error": str(exc)}, ok=False)

        def retry_note(attempt, sleep_s, exc):
            print(f"  retry {attempt + 1}: {sleep_s:.1f}s after {exc}", file=sys.stderr)

        for name, endpoint, prompt, model in (
            (
                "chat-responses-qwen3-8b",
                "responses",
                "Reply with exactly the single word pong and nothing else.",
                "qwen/qwen3-8b",
            ),
            (
                "chat-messages-qwen3-8b",
                "messages",
                "Reply with exactly the single word pong and nothing else.",
                "qwen/qwen3-8b",
            ),
            (
                "chat-responses-qwen3-4b",
                "responses",
                "Reply with exactly the single word ok and nothing else.",
                "qwen/qwen3-4b",
            ),
        ):
            t0 = time.perf_counter()
            try:
                result = c.chat(
                    [{"role": "user", "content": prompt}],
                    model=model,
                    lane="free",
                    max_tokens=32,
                    endpoint=endpoint,
                    on_retry=retry_note,
                )
                log(
                    name,
                    {
                        "ok": result.ok,
                        "model": result.model,
                        "endpoint": result.endpoint,
                        "text": result.text,
                        "usage": result.usage,
                        "flop_cost": result.flop_cost,
                        "request_id": result.request_id,
                        "miner": (result.receipt or {}).get("miner"),
                        "error": result.error,
                        "elapsed_s": round(time.perf_counter() - t0, 3),
                    },
                    ok=bool(result.ok and (result.text or "").strip()),
                )
            except Exception as exc:
                log(name, {"error": str(exc), "elapsed_s": round(time.perf_counter() - t0, 3)}, ok=False)

        t0 = time.perf_counter()
        try:
            quote = c.quote(
                [{"role": "user", "content": "Say pong"}],
                model="qwen/qwen3-8b",
                max_tokens=32,
            )
            raw = quote.quote or quote.raw
            log(
                "earn-quote-dry-run",
                {
                    "dry_run": quote.dry_run,
                    "executed": raw.get("executed"),
                    "hold_blocked": raw.get("hold_blocked"),
                    "estimated_flop": (raw.get("token_quote") or {}).get("estimated_flop"),
                    "elapsed_s": round(time.perf_counter() - t0, 3),
                },
                ok=bool(quote.ok and quote.dry_run and raw.get("executed") is False),
            )
        except Exception as exc:
            log("earn-quote-dry-run", {"error": str(exc)}, ok=False)

        usage = c.usage(limit=8)
        log("usage-log", {"summary": usage["summary"]}, ok=True)

    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    return 1 if failed else 0
