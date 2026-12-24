from __future__ import annotations

import json
from typing import Any

import requests

from .config import USER_AGENT
from .redact import redact_obj, redact_text


class HttpError(Exception):
    def __init__(self, status: int, message: str, body: Any = None, headers: dict | None = None):
        super().__init__(message)
        self.status = status
        self.body = body
        self.headers = headers or {}


class BrokerHttp:
    """HTTP client for the free broker. Uses a curl User-Agent (urllib is CF 1010-banned)."""

    def __init__(self, base: str, key: str, timeout_s: float):
        self.base = base.rstrip("/")
        self._key = key
        self.timeout_s = timeout_s
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            }
        )

    def close(self) -> None:
        self.session.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict | None = None,
        auth: bool = True,
        auth_style: str = "bearer",
        timeout_s: float | None = None,
    ) -> tuple[int, dict[str, str], Any]:
        url = path if path.startswith("http") else f"{self.base}{path}"
        headers: dict[str, str] = {}
        if auth:
            if auth_style in {"bearer", "both"}:
                headers["Authorization"] = f"Bearer {self._key}"
            if auth_style in {"x-api-key", "both"}:
                headers["x-api-key"] = self._key
                headers["anthropic-version"] = "2023-06-01"
        try:
            resp = self.session.request(
                method,
                url,
                json=json_body,
                headers=headers,
                timeout=timeout_s or self.timeout_s,
            )
        except requests.RequestException as exc:
            raise HttpError(0, redact_text(str(exc), [self._key])) from exc
        header_map = {k: v for k, v in resp.headers.items() if k.lower() not in {"authorization", "x-api-key", "cookie", "set-cookie"}}
        body: Any
        ctype = resp.headers.get("content-type", "")
        try:
            body = resp.json() if resp.content else None
        except ValueError:
            body = redact_text(resp.text[:4000], [self._key])
        body = redact_obj(body, [self._key])
        if resp.status_code >= 400:
            msg = _error_message(body) or f"HTTP {resp.status_code}"
            raise HttpError(resp.status_code, redact_text(msg, [self._key]), body, header_map)
        return resp.status_code, header_map, body


def _error_message(body: Any) -> str:
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err.get("code") or err)
        if isinstance(err, str):
            return err
        if body.get("message"):
            return str(body["message"])
    if isinstance(body, str):
        return body[:300]
    return ""


def interesting_headers(headers: dict[str, str]) -> dict[str, str]:
    keep = {}
    for k, v in headers.items():
        lk = k.lower()
        if any(
            s in lk
            for s in (
                "rate",
                "retry",
                "limit",
                "remaining",
                "reset",
                "request-id",
                "correlation",
                "cf-ray",
                "x-flop",
                "content-type",
            )
        ):
            keep[k] = v
    return keep
