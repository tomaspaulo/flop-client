from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .client import Client
from .config import Config


def _print(obj: Any) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _client() -> Client:
    return Client(Config.from_env())


def cmd_chat(args: argparse.Namespace) -> int:
    messages = [{"role": "user", "content": args.prompt}]
    retries: list[dict[str, Any]] = []

    def on_retry(attempt, sleep_s, exc):
        retries.append({"attempt": attempt, "sleep_s": round(sleep_s, 2), "error": str(exc)[:200]})
        print(f"retry {attempt + 1}: waiting {sleep_s:.1f}s after {exc}", file=sys.stderr)

    with _client() as c:
        result = c.chat(
            messages,
            model=args.model,
            lane=args.lane,
            max_tokens=args.max_tokens,
            endpoint=args.endpoint,
            on_retry=on_retry,
        )
    out = {
        "ok": result.ok,
        "lane": result.lane,
        "dry_run": result.dry_run,
        "model": result.model,
        "endpoint": result.endpoint,
        "text": result.text,
        "usage": result.usage,
        "flop_cost": result.flop_cost,
        "request_id": result.request_id,
        "error": result.error,
    }
    if result.receipt:
        out["miner"] = result.receipt.get("miner")
        out["channel_id"] = result.receipt.get("channelId")
        out["settlement"] = result.receipt.get("settlementStatus")
    if result.quote:
        out["quote"] = {
            k: result.quote[k]
            for k in (
                "token_quote",
                "typical_min_escrow_flop",
                "spend_hold_max_flop",
                "hold_blocked",
                "hold_reason",
                "note",
                "suggested_cli",
                "wallet_address",
            )
            if k in result.quote
        }
    if retries:
        out["retries"] = retries
    _print(out)
    return 0 if result.ok else 1


def cmd_quota(_args: argparse.Namespace) -> int:
    with _client() as c:
        _print(c.quota())
    return 0


def cmd_usage(args: argparse.Namespace) -> int:
    with _client() as c:
        _print(c.usage(limit=args.limit))
    return 0


def cmd_catalog(args: argparse.Namespace) -> int:
    with _client() as c:
        models = c.catalog.list_models(refresh=args.refresh)
    _print({"count": len(models), "models": models})
    return 0


def cmd_quote(args: argparse.Namespace) -> int:
    messages = [{"role": "user", "content": args.prompt}]
    with _client() as c:
        result = c.quote(messages, model=args.model, max_tokens=args.max_tokens, live_offers=args.live_offers)
    _print(result.quote or result.raw)
    return 0 if result.ok else 1


def cmd_smoke(_args: argparse.Namespace) -> int:
    from .smoke import run_smoke

    return run_smoke()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flop-client",
        description="Two-lane Flop client: free broker inference, or a dry-run quote for wallet spend.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    chat = sub.add_parser("chat", help="Send a chat turn (free lane lives; earn lane is dry-run only)")
    chat.add_argument("prompt")
    chat.add_argument("--lane", choices=("free", "earn"), default="free")
    chat.add_argument("--model", default="qwen/qwen3-8b")
    chat.add_argument("--max-tokens", type=int, default=32)
    chat.add_argument("--endpoint", choices=("responses", "messages"), default="responses")
    chat.set_defaults(func=cmd_chat)

    q = sub.add_parser("quota", help="Show free-lane remaining quota and earn-lane wallet balance (read-only)")
    q.set_defaults(func=cmd_quota)

    u = sub.add_parser("usage", help="Show local receipt log summary")
    u.add_argument("--limit", type=int, default=20)
    u.set_defaults(func=cmd_usage)

    cat = sub.add_parser("catalog", help="List models and aggregated miner prices")
    cat.add_argument("--refresh", action="store_true")
    cat.set_defaults(func=cmd_catalog)

    quote = sub.add_parser("quote", help="Dry-run quote for the earn lane (does not spend)")
    quote.add_argument("prompt")
    quote.add_argument("--model", default="qwen/qwen3-8b")
    quote.add_argument("--max-tokens", type=int, default=64)
    quote.add_argument("--live-offers", action="store_true", help="Also query official session offers (read-only)")
    quote.set_defaults(func=cmd_quote)

    sm = sub.add_parser("smoke", help="Run a few small live free-lane checks")
    sm.set_defaults(func=cmd_smoke)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
