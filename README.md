# flop-client

A lightweight, tested Python client for the [FLOP](https://github.com/flop-labs/network) decentralized AI-inference testnet.

It wraps the official FLOP testnet broker with the things you want in a real client: automatic retries with backoff, a local rate limiter, and redacted request receipts. It has one runtime dependency (`requests`) and ships a small command-line interface.

## Features

- **Retries.** Transient capacity and gateway failures (HTTP 500/502/503/429, "channel pool is full", missing standing offers, timeouts) are retried with exponential backoff and jitter. The broker's very short `Retry-After` hints are ignored when they are too small to help. Total wait is capped (90s by default). Client errors (4xx) and decode-policy rejections are not retried.
- **Rate limiting.** Inference calls share a process-safe local sliding window (20 requests/minute by default, matching the broker's `x-ratelimit-limit-inference` header), guarded by a file lock.
- **Redacted receipts.** Every request appends one JSONL receipt (lane, model, status, usage, FLOP cost, request id) to a local log. API keys and secret-looking fields are stripped before anything is written, and keys are never printed or logged.
- **Two lanes.**
  - **free**: live inference through the official broker at `https://broker.testnet.flop.network/v1`, via the OpenAI Responses-style `/v1/responses` or Anthropic Messages-style `/v1/messages` endpoints.
  - **earn**: a dry-run quote for wallet-paid sessions through the official FLOP CLI. It never opens a channel, signs a transaction, or moves FLOP. By default it reports `hold_blocked` because typical miner minimum escrow (5–9 FLOP) is above the built-in 4 FLOP spend hold.
- **Catalog.** `GET /v1/models` is cached for 60 seconds and summarized into aggregates (miner count, median FLOP per token) instead of dumping every miner entry.

## Installation

Requires Python 3.11 or newer.

```bash
git clone https://github.com/tomaspaulo/flop-client.git
cd flop-client
pip install -e .
```

This installs the `flop-client` command. You can also run it without installing: `python3 -m flop_client ...`.

## Configuration

The free lane reads your broker API key from a file. By default that file is `~/.config/flop/broker-key`.

```bash
mkdir -p ~/.config/flop
printf '%s' 'YOUR_BROKER_KEY' > ~/.config/flop/broker-key
chmod 600 ~/.config/flop/broker-key
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `FLOP_BROKER_KEY_FILE` (or `FLOP_KEY_PATH`) | `~/.config/flop/broker-key` | Free-lane broker API key file |
| `FLOP_WALLET_ADDRESS_FILE` | `~/.config/flop/testnet-wallet.address` | Public testnet wallet address (never the keystore) |
| `FLOP_CLI_JS` | `~/.config/flop/cli/dist/cli.js` | Optional path to the official `@flop-labs/cli` bundle; falls back to `flop` on `PATH` |
| `FLOP_CLIENT_DATA_DIR` | `~/.local/state/flop-client` (or `$XDG_STATE_HOME/flop-client`) | Receipts, catalog cache, rate-limit state |
| `FLOP_BROKER_BASE` | `https://broker.testnet.flop.network/v1` | Broker base URL |

## Usage

```bash
flop-client catalog                                   # list models and aggregated miner prices
flop-client chat "Reply with exactly the word pong."  # free-lane completion
flop-client chat "Summarize FLOP in one sentence." --endpoint messages --max-tokens 64
flop-client quota                                     # free-key remaining quota, wallet balance (read-only)
flop-client usage                                     # summary of local redacted receipts
flop-client quote "Summarize FLOP in one sentence." --max-tokens 64   # earn-lane dry-run quote
flop-client smoke                                     # a few small live free-lane checks
```

Python API:

```python
from flop_client import Client

with Client() as c:
    r = c.chat(
        [{"role": "user", "content": "Reply with exactly the single word pong and nothing else."}],
        model="qwen/qwen3-8b",
        lane="free",          # or "earn" for a dry-run quote
        endpoint="responses", # or "messages"
        max_tokens=32,
    )
    print(r.text, r.usage, r.flop_cost)
```

## Running tests

The unit tests need no network access and no keys.

```bash
pip install pytest
python -m pytest -q
```

## Implementation notes

- **Temperature.** Requests never send `temperature`, because miners pin the decode policy at 0.7 and reject `temperature: 0`.
- **HTTP.** Uses `requests` with a curl-style User-Agent, since Python `urllib`'s default User-Agent is rejected by Cloudflare (error 1010) on the broker.
- **Secrets.** Keys are read from files only, and the earn lane reads only the public wallet address, never a keystore.

## Scope

- Testnet only; this is not a production proxy.
- Free-lane inference does not earn vouchers; the earn lane is quote-only in this version.

## License

[MIT](LICENSE)
