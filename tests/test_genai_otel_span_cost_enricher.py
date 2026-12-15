"""Unit tests for genai_otel_span_cost_enricher."""
import io
import json
import unittest
from contextlib import redirect_stdout

from genai_otel_span_cost_enricher import (
    OtelEnricherError,
    default_pricing_catalog,
    enrich_otel_spans,
)
from genai_otel_span_cost_enricher.cli import main


class TestGenaiOtelSpanCostEnricher(unittest.TestCase):
    def test_exact_pricing_and_cache_savings_without_double_counting(self) -> None:
        spans = [
            {
                "trace_id": "t1",
                "span_id": "s1",
                "start_time_ns": 100_000_000,
                "end_time_ns": 350_000_000,
                "attributes": {
                    "gen_ai.system": "openai",
                    "gen_ai.request.model": "gpt-4o",
                    "gen_ai.agent.name": "planner",
                    "gen_ai.usage.input_tokens": 1_000_000,
                    "gen_ai.usage.cache_read.input_tokens": 600_000,
                    "gen_ai.usage.output_tokens": 200_000,
                },
            }
        ]
        rep = enrich_otel_spans(spans, default_pricing_catalog())
        sp = rep.enriched_spans[0]
        # uncached = 400k * $2.50/1M = $1.00; cached = 600k * $1.25/1M = $0.75; out = 200k * $10/1M = $2.00
        self.assertAlmostEqual(sp.input_cost_usd, 1.00, places=6)
        self.assertAlmostEqual(sp.cached_input_cost_usd, 0.75, places=6)
        self.assertAlmostEqual(sp.output_cost_usd, 2.00, places=6)
        self.assertAlmostEqual(sp.total_cost_usd, 3.75, places=6)
        self.assertAlmostEqual(sp.cache_savings_usd, 0.75, places=6)
        self.assertAlmostEqual(sp.duration_ms, 250.0, places=3)

    def test_otlp_attribute_list_and_unpriced_model_and_rollups(self) -> None:
        spans = [
            {
                "traceId": "t2",
                "spanId": "s1",
                "attributes": [
                    {"key": "gen_ai.provider.name", "value": {"stringValue": "openai"}},
                    {"key": "gen_ai.request.model", "value": {"stringValue": "o3-mini-2026"}},
                    {"key": "gen_ai.agent.name", "value": {"stringValue": "coder"}},
                    {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "100000"}},
                    {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "50000"}},
                    {"key": "gen_ai.usage.reasoning_tokens", "value": {"intValue": "30000"}},
                ],
            },
            {
                "traceId": "t2",
                "spanId": "s2",
                "attributes": {
                    "gen_ai.system": "custom",
                    "gen_ai.request.model": "unknown-local-7b",
                    "gen_ai.agent.name": "coder",
                    "gen_ai.usage.input_tokens": 500,
                    "gen_ai.usage.output_tokens": 100,
                },
            },
        ]
        rep = enrich_otel_spans(spans)
        self.assertEqual(rep.priced_spans, 1)
        self.assertEqual(rep.unpriced_spans, 1)
        self.assertEqual(rep.trace_rollups["t2"].unpriced_spans, 1)
        self.assertEqual(rep.agent_rollups["coder"].span_count, 2)

    def test_validation_errors(self) -> None:
        with self.assertRaises(OtelEnricherError):
            enrich_otel_spans([])
        with self.assertRaises(OtelEnricherError):
            enrich_otel_spans([{"attributes": {}}])

    def test_cli_demo(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["--demo"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["report"]["priced_spans"], 2)


if __name__ == "__main__":
    unittest.main()
