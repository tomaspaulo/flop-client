from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

from ..catalog import ModelCatalog, estimate_tokens, quote_flop
from ..config import Config, NETWORK

# Observed community floors, 2026-12. Not a live quote; used only as a warning.
TYPICAL_MIN_ESCROW_FLOP = (5.0, 9.0)


class EarnLane:
    """Wallet-spend lane. Quote and dry-run only — never opens a channel or signs a tx."""

    def __init__(self, cfg: Config, catalog: ModelCatalog):
        self.cfg = cfg
        self.catalog = catalog

    def _cli_prefix(self) -> list[str] | None:
        """How to invoke the official CLI: `node <cli.js>` if configured, else `flop` on PATH."""
        if self.cfg.cli_js.exists():
            return ["node", str(self.cfg.cli_js)]
        found = shutil.which("flop")
        return [found] if found else None

    def wallet_address(self) -> str | None:
        path = self.cfg.wallet_address_path
        if not path.exists():
            return None
        return path.read_text().strip() or None

    def quote(
        self,
        messages: list[dict],
        *,
        model: str,
        max_tokens: int = 64,
        live_offers: bool = False,
    ) -> dict[str, Any]:
        info = self.catalog.get(model)
        prompt = "\n".join(
            (m.get("content") if isinstance(m.get("content"), str) else "")
            for m in messages
        )
        prompt_tokens = estimate_tokens(prompt)
        token_quote = quote_flop(info or {}, prompt_tokens=prompt_tokens, completion_tokens=max_tokens) if info else {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": max_tokens,
            "estimated_flop": None,
            "incomplete": True,
        }
        hold = self.cfg.spend_hold_max_flop
        # Token-level catalog prices are tiny; wallet sessions today are bounded by
        # miner min-escrow, often 5–9 FLOP, which is above the spend hold.
        suggested_escrow = TYPICAL_MIN_ESCROW_FLOP[0]
        hold_blocked = suggested_escrow > hold
        address = self.wallet_address()
        cmd_prefix = self._cli_prefix()
        cli = " ".join(cmd_prefix) if cmd_prefix else "flop"
        # Command template only. It is not run. No keystore password, no key material.
        suggested_cli = (
            f"{cli} --network {NETWORK} session run "
            f"--model {model} --max-tokens {max_tokens} --max-flop <escrow-at-or-below-{hold}> "
            f"--via offer --miner <ss58> --endpoint <https-miner-url> --prompt <text>"
        )
        offers = None
        if live_offers:
            offers = self._read_only_offers(model, info)
        return {
            "ok": True,
            "lane": "earn",
            "dry_run": True,
            "executed": False,
            "model": model,
            "wallet_address": address,
            "token_quote": token_quote,
            "typical_min_escrow_flop": {"low": TYPICAL_MIN_ESCROW_FLOP[0], "high": TYPICAL_MIN_ESCROW_FLOP[1]},
            "spend_hold_max_flop": hold,
            "hold_blocked": hold_blocked,
            "hold_reason": (
                f"Typical miner min-escrow is {TYPICAL_MIN_ESCROW_FLOP[0]}–{TYPICAL_MIN_ESCROW_FLOP[1]} FLOP, "
                f"which is above the current spend hold of {hold} FLOP. This lane will not open a session."
                if hold_blocked
                else f"Any live run would have to keep --max-flop at or below the {hold} FLOP spend hold."
            ),
            "note": (
                "This is a quote only. The official SDK/CLI would spend faucet FLOP from the main "
                "wallet on a settled compute channel (that spend can earn vouchers). Catalog token "
                "prices are not the same as today's min-escrow floors. No session was opened and "
                "no FLOP was moved."
            ),
            "suggested_cli": suggested_cli,
            "live_offers": offers,
            "text": None,
        }

    def complete(self, messages: list[dict], *, model: str, max_tokens: int = 64, **_kwargs) -> dict[str, Any]:
        # Always dry-run. The interface exists so callers can switch lanes later
        # without changing shape; this prototype must not spend.
        quote = self.quote(messages, model=model, max_tokens=max_tokens)
        quote["error"] = "earn lane is dry-run only; no paid session was opened"
        return quote

    def _read_only_offers(self, model: str, info: dict | None) -> dict[str, Any]:
        """Read-only official CLI: session offers (no wallet, no channel open)."""
        prefix = self._cli_prefix()
        if prefix is None:
            return {"ok": False, "error": "official CLI not found (set FLOP_CLI_JS or install `flop` on PATH)"}
        model_hash = (info or {}).get("model_hash")
        cmd = [*prefix, "--network", NETWORK, "session", "offers", "--json"]
        if model_hash:
            cmd.extend(["--model-hash", str(model_hash)])
        cmd.extend(["--max-flop", str(self.cfg.spend_hold_max_flop)])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "error": f"offers lookup failed: {type(exc).__name__}"}
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "cli failed")[-400:]
            return {"ok": False, "error": err, "returncode": proc.returncode}
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return {"ok": False, "error": "offers output was not JSON", "preview": proc.stdout[:200]}
        return {"ok": True, "data": data}

    def balance(self) -> dict[str, Any]:
        address = self.wallet_address()
        if not address:
            return {"ok": False, "error": "wallet address file missing"}
        prefix = self._cli_prefix()
        if prefix is None:
            return {"ok": True, "address": address, "balance": None, "note": "CLI not found; address only"}
        cmd = [*prefix, "--network", NETWORK, "balance", address, "--json"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "address": address, "error": type(exc).__name__}
        if proc.returncode != 0:
            return {
                "ok": False,
                "address": address,
                "error": (proc.stderr or proc.stdout or "balance failed")[-400:],
            }
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return {"ok": True, "address": address, "raw_preview": proc.stdout[:300]}
        return {"ok": True, "address": address, "data": data}
