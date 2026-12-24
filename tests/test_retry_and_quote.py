import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from flop_client.catalog import estimate_tokens, quote_flop, summarize_model
from flop_client.http import HttpError
from flop_client.lanes.free import messages_to_anthropic_body, messages_to_responses_body
from flop_client.rate_limit import InferenceRateLimiter
from flop_client.redact import redact_obj, redact_text
from flop_client.retry import is_retryable, retry_after_s


class RedactTests(unittest.TestCase):
    def test_redacts_key_and_headers(self):
        key = "flop_secret_key_abcdefghijklmnopqrstuv"
        text = f"Authorization: Bearer {key} and also {key}"
        out = redact_text(text, [key])
        self.assertNotIn(key, out)
        self.assertIn("[REDACTED_KEY]", out)
        obj = redact_obj({"api_key": key, "usage": {"tokens": 3}}, [key])
        self.assertEqual(obj["api_key"], f"[REDACTED len={len(key)}]")
        self.assertEqual(obj["usage"]["tokens"], 3)


class RetryTests(unittest.TestCase):
    def test_retryable_capacity_errors(self):
        self.assertTrue(is_retryable(HttpError(503, "no valid miner-signed standing offer")))
        self.assertTrue(is_retryable(HttpError(500, "gateway channel pool is full")))
        self.assertTrue(is_retryable(HttpError(502, "error code: 502")))
        self.assertTrue(is_retryable(HttpError(503, "TimeoutError: The operation was aborted due to timeout")))
        self.assertTrue(is_retryable(HttpError(500, "miner capacity fully reserved")))
        self.assertTrue(is_retryable(HttpError(500, "info proof refused: HTTP 429")))


    def test_not_retryable_client_and_policy_errors(self):
        self.assertFalse(is_retryable(HttpError(400, "unsupported_capability")))
        self.assertFalse(is_retryable(HttpError(404, "model_not_found")))
        self.assertFalse(
            is_retryable(
                HttpError(
                    503,
                    "MinerTurnRejectedError: temperature 0 conflicts with the pinned decode policy (serves 0.7)",
                )
            )
        )
        self.assertFalse(is_retryable(HttpError(401, "unauthorized")))

    def test_ignores_tiny_retry_after(self):
        delay = retry_after_s({"Retry-After": "1"}, 0)
        self.assertGreaterEqual(delay, 3.0)


class MessageMappingTests(unittest.TestCase):
    def test_responses_omits_temperature_and_maps_system(self):
        body = messages_to_responses_body(
            [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": "pong"},
            ],
            "qwen/qwen3-8b",
            32,
        )
        self.assertNotIn("temperature", body)
        self.assertEqual(body["instructions"], "Be brief.")
        self.assertEqual(body["max_output_tokens"], 32)
        self.assertEqual(body["model"], "qwen/qwen3-8b")

    def test_anthropic_omits_temperature(self):
        body = messages_to_anthropic_body(
            [{"role": "user", "content": "pong"}],
            "qwen/qwen3-8b",
            16,
        )
        self.assertNotIn("temperature", body)
        self.assertEqual(body["max_tokens"], 16)


class QuoteTests(unittest.TestCase):
    def test_token_quote_math(self):
        model = summarize_model(
            {
                "id": "qwen/qwen3-8b",
                "supported_parameters": ["max_tokens", "temperature", "tools"],
                "x-flop": {
                    "price_sources": [
                        {
                            "flop_per_gn": "0.00000002",
                            "gn_per_prompt_token": "17",
                            "gn_per_completion_token": "17",
                        }
                    ]
                },
            }
        )
        self.assertTrue(model["supports_tools"])
        q = quote_flop(model, prompt_tokens=23, completion_tokens=2)
        # 23*2e-8*17 + 2*2e-8*17 = 8.5e-6
        self.assertAlmostEqual(q["estimated_flop"], 8.5e-6, places=12)
        self.assertGreaterEqual(estimate_tokens("abcd"), 1)


class RateLimitTests(unittest.TestCase):
    def test_sliding_window(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "rl.json"
            lim = InferenceRateLimiter(path, per_min=2)
            self.assertEqual(lim.wait_and_acquire(), 0.0)
            self.assertEqual(lim.wait_and_acquire(), 0.0)
            data = json.loads(path.read_text())
            self.assertEqual(len(data["stamps"]), 2)
            # The third acquire should want to wait; don't actually sleep a minute.
            delay = lim._try_acquire()
            self.assertGreater(delay, 0)


if __name__ == "__main__":
    unittest.main()
