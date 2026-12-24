from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .catalog import ModelCatalog
from .config import Config
from .http import BrokerHttp
from .lanes.earning import EarnLane
from .lanes.free import FreeLane
from .rate_limit import InferenceRateLimiter
from .receipts import ReceiptLog
from .redact import load_secret_file


@dataclass
class ChatResult:
    ok: bool
    lane: str
    model: str | None
    text: str | None
    dry_run: bool = False
    usage: dict[str, Any] = field(default_factory=dict)
    receipt: dict[str, Any] | None = None
    flop_cost: float | None = None
    error: str | None = None
    endpoint: str | None = None
    request_id: str | None = None
    quote: dict[str, Any] | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_lane(cls, data: dict[str, Any]) -> "ChatResult":
        return cls(
            ok=bool(data.get("ok")),
            lane=str(data.get("lane") or ""),
            model=data.get("model"),
            text=data.get("text"),
            dry_run=bool(data.get("dry_run")),
            usage=data.get("usage") or data.get("token_quote") or {},
            receipt=data.get("receipt"),
            flop_cost=data.get("flop_cost")
            if data.get("flop_cost") is not None
            else (data.get("token_quote") or {}).get("estimated_flop"),
            error=data.get("error"),
            endpoint=data.get("endpoint"),
            request_id=data.get("request_id"),
            quote=data if data.get("lane") == "earn" else None,
            raw=data,
        )


class Client:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config.from_env()
        self.cfg.ensure_data_dir()
        self._key = load_secret_file(self.cfg.broker_key_path)
        self.http = BrokerHttp(self.cfg.broker_base, self._key, self.cfg.http_timeout_s)
        self.limiter = InferenceRateLimiter(self.cfg.rate_limit_path, self.cfg.inference_per_min)
        self.receipts = ReceiptLog(self.cfg.receipts_path)
        self.catalog = ModelCatalog(self.cfg, self.http)
        self.free = FreeLane(self.http, self.limiter)
        self.earn = EarnLane(self.cfg, self.catalog)

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def chat(
        self,
        messages: list[dict],
        model: str = "qwen/qwen3-8b",
        lane: str = "free",
        *,
        max_tokens: int = 64,
        endpoint: str = "responses",
        on_retry=None,
    ) -> ChatResult:
        if lane not in {"free", "earn"}:
            raise ValueError("lane must be 'free' or 'earn'")
        if not messages:
            raise ValueError("messages must be a non-empty OpenAI-style list")
        if lane == "free":
            try:
                data = self.free.complete(
                    messages,
                    model=model,
                    max_tokens=max_tokens,
                    endpoint=endpoint,
                    on_retry=on_retry,
                )
            except Exception as exc:
                data = {
                    "ok": False,
                    "lane": "free",
                    "dry_run": False,
                    "model": model,
                    "endpoint": endpoint,
                    "text": None,
                    "error": str(exc),
                    "status": getattr(exc, "status", None),
                }
            self._log_free(data, model=model)
            return ChatResult.from_lane(data)
        data = self.earn.complete(messages, model=model, max_tokens=max_tokens)
        self._log_earn(data, model=model)
        return ChatResult.from_lane(data)

    def quote(self, messages: list[dict], model: str = "qwen/qwen3-8b", *, max_tokens: int = 64, live_offers: bool = False) -> ChatResult:
        data = self.earn.quote(messages, model=model, max_tokens=max_tokens, live_offers=live_offers)
        self._log_earn(data, model=model)
        return ChatResult.from_lane(data)

    def quota(self) -> dict[str, Any]:
        free = self.free.quota()
        earn = self.earn.balance()
        return {"free": free, "earn": earn}

    def usage(self, limit: int | None = 20) -> dict[str, Any]:
        return {"summary": self.receipts.summarize(), "recent": self.receipts.read(limit=limit)}

    def _log_free(self, data: dict[str, Any], *, model: str) -> None:
        receipt = data.get("receipt") or {}
        self.receipts.append(
            {
                "lane": "free",
                "ok": data.get("ok"),
                "dry_run": False,
                "model": data.get("model") or model,
                "endpoint": data.get("endpoint"),
                "status": data.get("status"),
                "request_id": data.get("request_id"),
                "usage": data.get("usage"),
                "flop_cost": data.get("flop_cost"),
                "miner": receipt.get("miner") if isinstance(receipt, dict) else None,
                "channel_id": receipt.get("channelId") if isinstance(receipt, dict) else None,
                "settlement": receipt.get("settlementStatus") if isinstance(receipt, dict) else None,
                "text_preview": (data.get("text") or "")[:200],
                "error": data.get("error"),
            }
        )

    def _log_earn(self, data: dict[str, Any], *, model: str) -> None:
        tq = data.get("token_quote") or {}
        self.receipts.append(
            {
                "lane": "earn",
                "ok": data.get("ok"),
                "dry_run": True,
                "executed": False,
                "model": data.get("model") or model,
                "usage": tq,
                "flop_cost": None,
                "estimated_flop": tq.get("estimated_flop"),
                "hold_blocked": data.get("hold_blocked"),
                "error": data.get("error"),
            }
        )
