"""CLI entrypoint for genai-otel-span-cost-enricher."""
import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .core import OtelEnricherError, default_pricing_catalog, enrich_otel_spans


DEMO_SPANS = [
    {
        "trace_id": "tr-demo-001",
        "span_id": "sp-1",
        "start_time_ns": 1_000_000_000,
        "end_time_ns": 1_420_000_000,
        "attributes": {
            "gen_ai.system": "openai",
            "gen_ai.request.model": "gpt-4o-2024-11-20",
            "gen_ai.agent.name": "planner",
            "gen_ai.usage.input_tokens": 4000,
            "gen_ai.usage.cache_read.input_tokens": 3000,
            "gen_ai.usage.output_tokens": 600,
        },
    },
    {
        "trace_id": "tr-demo-001",
        "span_id": "sp-2",
        "start_time_ns": 1_500_000_000,
        "end_time_ns": 1_850_000_000,
        "attributes": [
            {"key": "gen_ai.provider.name", "value": {"stringValue": "anthropic"}},
            {"key": "gen_ai.request.model", "value": {"stringValue": "claude-sonnet-4-20250514"}},
            {"key": "gen_ai.agent.name", "value": {"stringValue": "reviewer"}},
            {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "2000"}},
            {"key": "gen_ai.usage.cache_read.input_tokens", "value": {"intValue": "1500"}},
            {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "400"}},
        ],
    },
]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="genai-otel-span-cost-enricher",
        description="Enrich OpenTelemetry gen_ai.* trace spans with versioned USD cost rollups.",
    )
    parser.add_argument("--spans-json", default=None, help="Path to JSON list of OTel span objects")
    parser.add_argument("--no-cache-included", action="store_true", help="Treat input_tokens as uncached-only")
    parser.add_argument("--demo", action="store_true", help="Run built-in multi-agent OTel enrichment demo")
    args = parser.parse_args(argv)

    raw = DEMO_SPANS
    if args.spans_json and not args.demo:
        raw = json.loads(Path(args.spans_json).read_text(encoding="utf-8"))

    try:
        report = enrich_otel_spans(
            spans=raw,
            catalog=default_pricing_catalog(),
            cached_included_in_input=not args.no_cache_included,
        )
        print(json.dumps({"status": "ok", "report": report.to_dict()}, indent=2))
        return 0
    except (OtelEnricherError, TypeError, ValueError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
