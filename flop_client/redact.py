from __future__ import annotations

import re
from typing import Any

_SECRET_KEY = re.compile(
    r"(api[_-]?key|authorization|secret|access_token|password|bearer)",
    re.I,
)
# Official free keys observed to start with "flo" and be ~37 chars.
_KEY_LIKE = re.compile(r"\bflo[0-9A-Za-z_-]{20,}\b")


def redact_text(text: str, extra_secrets: list[str] | None = None) -> str:
    if not text:
        return text
    out = text
    for secret in extra_secrets or []:
        if secret:
            out = out.replace(secret, "[REDACTED_KEY]")
    out = _KEY_LIKE.sub("[REDACTED_KEY]", out)
    return out


def redact_obj(obj: Any, extra_secrets: list[str] | None = None) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if _SECRET_KEY.search(k) and k.lower() not in {"tokens", "max_tokens", "max_output_tokens"}:
                if isinstance(v, str):
                    out[k] = f"[REDACTED len={len(v)}]"
                else:
                    out[k] = "[REDACTED]"
            else:
                out[k] = redact_obj(v, extra_secrets)
        return out
    if isinstance(obj, list):
        return [redact_obj(x, extra_secrets) for x in obj]
    if isinstance(obj, str):
        return redact_text(obj, extra_secrets)
    return obj


def load_secret_file(path) -> str:
    """Read a secret from a file. Never log the return value."""
    text = path.read_text().strip()
    if not text:
        raise FileNotFoundError(f"empty secret file: {path}")
    return text
