from __future__ import annotations

import json
import time
from typing import Any

from .config import Config
from .http import BrokerHttp
from .redact import redact_obj


def _f(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class ModelCatalog:
    def __init__(self, cfg: Config, http: BrokerHttp | None = None):
        self.cfg = cfg
        self.http = http

    def list_models(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        raw = self._load(refresh=refresh)
        return [summarize_model(m) for m in raw.get("data") or []]

    def get(self, model_id: str, *, refresh: bool = False) -> dict[str, Any] | None:
        raw = self._load(refresh=refresh)
        for m in raw.get("data") or []:
            if m.get("id") == model_id:
                return summarize_model(m)
        return None

    def raw(self, *, refresh: bool = False) -> dict[str, Any]:
        return self._load(refresh=refresh)

    def _load(self, *, refresh: bool) -> dict[str, Any]:
        path = self.cfg.catalog_cache_path
        if not refresh and path.exists():
            try:
                cached = json.loads(path.read_text())
                age = time.time() - float(cached.get("fetched_at") or 0)
                if age < self.cfg.catalog_ttl_s and cached.get("payload"):
                    return cached["payload"]
            except (json.JSONDecodeError, OSError, TypeError, ValueError):
                pass
        if self.http is None:
            raise RuntimeError("catalog refresh needs an HTTP client")
        # Public catalog; no auth required.
        _, _, body = self.http.request("GET", "/models", auth=False, timeout_s=90)
        if not isinstance(body, dict) or "data" not in body:
            raise RuntimeError("unexpected /models response")
        self.cfg.ensure_data_dir()
        path.write_text(
            json.dumps({"fetched_at": time.time(), "payload": redact_obj(body)}, default=str)
        )
        return body


def summarize_model(model: dict[str, Any]) -> dict[str, Any]:
    xf = model.get("x-flop") or {}
    sources = xf.get("price_sources") or []
    gn_p = [_f(s.get("gn_per_prompt_token")) for s in sources]
    gn_c = [_f(s.get("gn_per_completion_token")) for s in sources]
    fpg = [_f(s.get("flop_per_gn")) for s in sources]
    gn_p = [x for x in gn_p if x is not None]
    gn_c = [x for x in gn_c if x is not None]
    fpg = [x for x in fpg if x is not None]
    med = lambda xs: sorted(xs)[len(xs) // 2] if xs else None
    gn_prompt = med(gn_p)
    gn_completion = med(gn_c)
    flop_per_gn = med(fpg)
    flop_per_prompt_token = (
        flop_per_gn * gn_prompt if flop_per_gn is not None and gn_prompt is not None else None
    )
    flop_per_completion_token = (
        flop_per_gn * gn_completion
        if flop_per_gn is not None and gn_completion is not None
        else None
    )
    return {
        "id": model.get("id"),
        "name": model.get("name"),
        "context_length": model.get("context_length"),
        "supported_parameters": model.get("supported_parameters") or [],
        "supports_tools": "tools" in (model.get("supported_parameters") or []),
        "capacity_tpm": xf.get("capacity_tpm"),
        "model_hash": xf.get("model_hash"),
        "quantization": xf.get("quantization"),
        "registry_model": xf.get("registry_model"),
        "miner_count": len(sources),
        "flop_per_gn": flop_per_gn,
        "gn_per_prompt_token": gn_prompt,
        "gn_per_completion_token": gn_completion,
        "flop_per_prompt_token": flop_per_prompt_token,
        "flop_per_completion_token": flop_per_completion_token,
    }


def estimate_tokens(text: str) -> int:
    # Rough, used only for quotes.
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def quote_flop(model: dict[str, Any], *, prompt_tokens: int, completion_tokens: int) -> dict[str, Any]:
    p = model.get("flop_per_prompt_token")
    c = model.get("flop_per_completion_token")
    prompt_cost = (p or 0) * prompt_tokens
    completion_cost = (c or 0) * completion_tokens
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "flop_per_prompt_token": p,
        "flop_per_completion_token": c,
        "estimated_flop": prompt_cost + completion_cost,
        "incomplete": p is None or c is None,
    }
