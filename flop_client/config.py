from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _home_config_dir() -> Path:
    return Path.home() / ".config" / "flop"


def _default_data_dir() -> Path:
    xdg = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return base / "flop-client"


DEFAULT_BROKER_BASE = "https://broker.testnet.flop.network/v1"
# Key and address files live under ~/.config/flop by default; override with env vars.
DEFAULT_BROKER_KEY_PATH = _home_config_dir() / "broker-key"
DEFAULT_WALLET_ADDRESS_PATH = _home_config_dir() / "testnet-wallet.address"
# Optional path to the official @flop-labs/cli bundle (dist/cli.js). If it is not
# present, the earn lane falls back to a `flop` binary on PATH.
DEFAULT_CLI_JS = _home_config_dir() / "cli" / "dist" / "cli.js"
# Local receipts, catalog cache, and rate-limit state.
DEFAULT_DATA_DIR = _default_data_dir()

# Official quickstart / observed broker header, 2026-12-03.
INFERENCE_PER_MIN = 20
# Ignore the broker's Retry-After: 1; it is too short for 10–75s capacity failures.
MIN_RETRY_AFTER_S = 3.0
RETRY_INITIAL_S = 5.0
RETRY_MAX_SLEEP_S = 30.0
RETRY_TOTAL_WAIT_S = 90.0
RETRY_FACTOR = 2.0
CATALOG_TTL_S = 60.0
HTTP_TIMEOUT_S = 180.0
# Observed Cloudflare 1010 on Python-urllib's default UA; curl UA is allowed.
USER_AGENT = "curl/8.14.1"
SPEND_HOLD_MAX_FLOP = 4.0
NETWORK = "testnet"


def _path_from_env(names: str | tuple[str, ...], default: Path) -> Path:
    if isinstance(names, str):
        names = (names,)
    for name in names:
        raw = os.environ.get(name)
        if raw:
            return Path(raw).expanduser()
    return default


@dataclass(frozen=True)
class Config:
    broker_base: str = DEFAULT_BROKER_BASE
    broker_key_path: Path = DEFAULT_BROKER_KEY_PATH
    wallet_address_path: Path = DEFAULT_WALLET_ADDRESS_PATH
    cli_js: Path = DEFAULT_CLI_JS
    data_dir: Path = DEFAULT_DATA_DIR
    inference_per_min: int = INFERENCE_PER_MIN
    spend_hold_max_flop: float = SPEND_HOLD_MAX_FLOP
    catalog_ttl_s: float = CATALOG_TTL_S
    http_timeout_s: float = HTTP_TIMEOUT_S

    @classmethod
    def from_env(cls) -> "Config":
        base = os.environ.get("FLOP_BROKER_BASE", DEFAULT_BROKER_BASE).rstrip("/")
        return cls(
            broker_base=base,
            broker_key_path=_path_from_env(
                ("FLOP_BROKER_KEY_FILE", "FLOP_KEY_PATH"), DEFAULT_BROKER_KEY_PATH
            ),
            wallet_address_path=_path_from_env(
                "FLOP_WALLET_ADDRESS_FILE", DEFAULT_WALLET_ADDRESS_PATH
            ),
            cli_js=_path_from_env("FLOP_CLI_JS", DEFAULT_CLI_JS),
            data_dir=_path_from_env("FLOP_CLIENT_DATA_DIR", _default_data_dir()),
        )

    @property
    def receipts_path(self) -> Path:
        return self.data_dir / "receipts.jsonl"

    @property
    def catalog_cache_path(self) -> Path:
        return self.data_dir / "catalog-cache.json"

    @property
    def rate_limit_path(self) -> Path:
        return self.data_dir / "rate-limit.json"

    def ensure_data_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        # The data dir may hold receipts; keep it owner-readable only when possible
        try:
            self.data_dir.chmod(0o700)
        except OSError:
            pass
