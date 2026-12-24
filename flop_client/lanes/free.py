from __future__ import annotations

from typing import Any

from ..http import BrokerHttp, HttpError, interesting_headers
from ..rate_limit import InferenceRateLimiter
from ..retry import with_retry


def messages_to_responses_body(messages: list[dict], model: str, max_tokens: int) -> dict[str, Any]:
    instructions = None
    input_items = []
    for msg in messages:
        role = msg.get("role") or "user"
        content = msg.get("content")
        if role == "system":
            text = content if isinstance(content, str) else str(content)
            instructions = (instructions + "\n" + text) if instructions else text
            continue
        input_items.append({"role": role, "content": content})
    if not input_items and instructions:
        input_items = [{"role": "user", "content": instructions}]
        instructions = None
    body: dict[str, Any] = {
        "model": model,
        "max_output_tokens": max_tokens,
        "input": input_items if len(input_items) != 1 or not isinstance(input_items[0].get("content"), str) else input_items[0]["content"],
        "store": False,
    }
    if instructions:
        body["instructions"] = instructions
    # Intentionally omit temperature (miners pin decode policy at 0.7; 0 is rejected).
    return body


def messages_to_anthropic_body(messages: list[dict], model: str, max_tokens: int) -> dict[str, Any]:
    system = None
    rest = []
    for msg in messages:
        role = msg.get("role") or "user"
        if role == "system":
            text = msg.get("content") if isinstance(msg.get("content"), str) else str(msg.get("content"))
            system = (system + "\n" + text) if system else text
            continue
        rest.append({"role": role, "content": msg.get("content")})
    body: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "messages": rest or messages}
    if system:
        body["system"] = system
    return body


def extract_responses_text(body: dict) -> str:
    if body.get("output_text"):
        return str(body["output_text"])
    parts = []
    for item in body.get("output") or []:
        if not isinstance(item, dict):
            continue
        for block in item.get("content") or []:
            if isinstance(block, dict) and block.get("text"):
                parts.append(block["text"])
    return "".join(parts)


def extract_anthropic_text(body: dict) -> str:
    parts = []
    for block in body.get("content") or []:
        if isinstance(block, dict) and block.get("type") in {None, "text"} and block.get("text"):
            parts.append(block["text"])
    return "".join(parts)


def extract_receipt(body: dict) -> dict | None:
    if not isinstance(body, dict):
        return None
    if body.get("x_flop_receipt"):
        return body["x_flop_receipt"]
    meta = body.get("metadata") or {}
    if isinstance(meta, dict) and meta.get("flop_receipt"):
        return meta["flop_receipt"]
    return None


def extract_flop_cost(body: dict, receipt: dict | None) -> float | None:
    meta = body.get("metadata") if isinstance(body, dict) else None
    if isinstance(meta, dict) and isinstance(meta.get("flop_cost"), (int, float)):
        return float(meta["flop_cost"])
    if not isinstance(receipt, dict):
        return None
    snap = receipt.get("priceSnapshot") or {}
    usage = body.get("usage") if isinstance(body, dict) else {}
    if not isinstance(snap, dict) or not isinstance(usage, dict):
        return None
    try:
        flop_per_gn = float(snap.get("flopPerGn") or snap.get("flop_per_gn"))
        gn_p = float(snap.get("gnPerPromptToken") or snap.get("gn_per_prompt_token"))
        gn_c = float(snap.get("gnPerCompletionToken") or snap.get("gn_per_completion_token"))
        prompt = float(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        completion = float(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    except (TypeError, ValueError):
        return None
    return flop_per_gn * (gn_p * prompt + gn_c * completion)


def extract_usage(body: dict) -> dict:
    usage = body.get("usage") if isinstance(body, dict) else None
    return usage if isinstance(usage, dict) else {}


class FreeLane:
    def __init__(self, http: BrokerHttp, limiter: InferenceRateLimiter):
        self.http = http
        self.limiter = limiter

    def complete(
        self,
        messages: list[dict],
        *,
        model: str,
        max_tokens: int = 64,
        endpoint: str = "responses",
        on_retry=None,
    ) -> dict[str, Any]:
        if endpoint not in {"responses", "messages"}:
            raise ValueError("free lane supports only 'responses' or 'messages' (the endpoints that worked)")

        def op():
            self.limiter.wait_and_acquire()
            if endpoint == "responses":
                status, headers, body = self.http.request(
                    "POST",
                    "/responses",
                    json_body=messages_to_responses_body(messages, model, max_tokens),
                    auth=True,
                    auth_style="bearer",
                )
            else:
                status, headers, body = self.http.request(
                    "POST",
                    "/messages",
                    json_body=messages_to_anthropic_body(messages, model, max_tokens),
                    auth=True,
                    auth_style="x-api-key",
                )
            if not isinstance(body, dict):
                raise HttpError(status, "non-JSON success body", body, headers)
            return status, headers, body

        status, headers, body = with_retry(op, on_retry=on_retry)
        receipt = extract_receipt(body)
        text = extract_responses_text(body) if endpoint == "responses" else extract_anthropic_text(body)
        return {
            "ok": True,
            "lane": "free",
            "dry_run": False,
            "endpoint": endpoint,
            "status": status,
            "model": body.get("model") or model,
            "text": text,
            "usage": extract_usage(body),
            "receipt": receipt,
            "flop_cost": extract_flop_cost(body, receipt),
            "headers": interesting_headers(headers),
            "request_id": headers.get("x-request-id") or headers.get("X-Request-Id") or body.get("id"),
            "raw_keys": sorted(body.keys()),
        }

    def quota(self) -> dict[str, Any]:
        _, headers, body = self.http.request("GET", "/keys/me", auth=True, auth_style="bearer")
        if not isinstance(body, dict):
            raise HttpError(0, "unexpected keys/me body", body, headers)
        return {
            "lane": "free",
            "credential": body.get("credential"),
            "enabled": body.get("enabled"),
            "remaining_quota": body.get("remaining_quota"),
            "agent_remaining_raw": body.get("agent_remaining_raw"),
            "pool_remaining_raw": body.get("pool_remaining_raw"),
            "agent_retry_at_ms": body.get("agent_retry_at_ms"),
            "pool_retry_at_ms": body.get("pool_retry_at_ms"),
            "headers": interesting_headers(headers),
        }
