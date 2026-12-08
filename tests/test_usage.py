import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from open_ai_intelligence_hub import load_snapshot, quote_usage


class UsageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = load_snapshot()

    def quote(self, provider, model, usage):
        return quote_usage(self.snapshot, provider, model, usage)

    def test_openai_inclusive_cache_and_reasoning(self):
        result = self.quote("openai", "gpt-6.2-sol", {
            "input_tokens": 50_000, "input_tokens_details": {"cached_tokens": 10_000},
            "output_tokens": 1_000, "output_tokens_details": {"reasoning_tokens": 900},
            "total_tokens": 51_000,
        })
        self.assertEqual(result["input_tokens"], 50_000)
        self.assertEqual(result["output_tokens"], 1_000)
        self.assertEqual(result["estimated_usd"], "0.091")

    def test_anthropic_cache_reads_cross_inclusive_band_boundary(self):
        result = self.quote("anthropic", "claude-haiku-5-5", {
            "input_tokens": 99_999, "output_tokens": 1, "cache_read_input_tokens": 2,
            "cache_creation_input_tokens": 0,
        })
        self.assertEqual(result["input_tokens"], 100_001)
        self.assertEqual(result["rate_id"], "claude-haiku-5-5/standard-long")
        self.assertEqual(result["estimated_usd"], "0.0500021")

    def test_missing_optional_anthropic_cache_counts(self):
        result = self.quote("anthropic", "claude-sonnet-5-5", {
            "input_tokens": 1000, "output_tokens": 500,
        })
        self.assertEqual(result["estimated_usd"], "0.007")

    def test_refuse_cache_writes(self):
        cases = (
            ("openai", "gpt-6.2-sol", {"input_tokens_details": {
                "cached_tokens": 0, "cache_write_tokens": 10}}),
            ("anthropic", "claude-sonnet-5-5", {"cache_creation_input_tokens": 5,
                "cache_creation": {"ephemeral_5m_input_tokens": 5}}),
        )
        for provider, model, extra in cases:
            with self.subTest(provider=provider), self.assertRaisesRegex(ValueError, "cache-write"):
                self.quote(provider, model, {"input_tokens": 100, "output_tokens": 1, **extra})

    def test_invalid_usage_and_mismatched_model_fail(self):
        base = {"input_tokens": 100, "output_tokens": 10,
                "input_tokens_details": {"cached_tokens": 5}}
        cases = (
            ("openai", "gpt-6.2-sol", {**base, "input_tokens": True}, "nonnegative integer"),
            ("openai", "gpt-6.2-sol", {**base, "total_tokens": 109}, "disagrees"),
            ("openai", "gpt-6.2-sol", {**base, "input_tokens_details": {}}, "cached_tokens"),
            ("openai", "gpt-6.2-sol", {**base, "input_tokens_details": {"cached_tokens": 101}}, "subset"),
            ("openai", "claude-sonnet-5-5", base, "selected catalog provider"),
            ("openai", "gpt-6.2-sol", [], "JSON object"),
            ("anthropic", "claude-sonnet-5-5", {**base, "cache_creation":
                {"ephemeral_5m_input_tokens": 1}}, "breakdown disagrees"),
        )
        for provider, model, usage, pattern in cases:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(ValueError, pattern):
                self.quote(provider, model, usage)

    def test_cli_does_not_produce_quote_for_unsupported_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = Path(directory) / "usage.json"
            usage.write_text(json.dumps({"input_tokens": 10, "output_tokens": 2,
                                         "cache_creation_input_tokens": 4}))
            proc = subprocess.run([
                sys.executable, "-m", "open_ai_intelligence_hub.cli", "quote-usage",
                "claude-sonnet-5-5", "--provider", "anthropic", "--usage", str(usage),
            ], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("cache-write", proc.stderr)
