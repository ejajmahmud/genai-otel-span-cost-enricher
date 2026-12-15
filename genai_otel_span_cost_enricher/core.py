"""Core OpenTelemetry gen_ai.* span parser, versioned pricing lookup, and FinOps rollups."""
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple


class OtelEnricherError(ValueError):
    """Raised when pricing catalog or OTel span payloads are invalid."""


@dataclass(frozen=True)
class ModelPricingEntry:
    """Per-million-token USD rates for a model and pricing catalog version."""

    model_pattern: str
    provider: str
    input_per_1m: float
    output_per_1m: float
    cached_input_per_1m: float = 0.0
    cache_write_per_1m: float = 0.0
    reasoning_per_1m: Optional[float] = None  # Defaults to output_per_1m when None

    def __post_init__(self) -> None:
        if not self.model_pattern:
            raise OtelEnricherError("model_pattern must be non-empty.")
        for rate in (self.input_per_1m, self.output_per_1m, self.cached_input_per_1m, self.cache_write_per_1m):
            if rate < 0.0:
                raise OtelEnricherError("Token rates must be non-negative.")
        if self.reasoning_per_1m is not None and self.reasoning_per_1m < 0.0:
            raise OtelEnricherError("reasoning_per_1m must be non-negative.")

    @property
    def effective_reasoning_per_1m(self) -> float:
        return self.output_per_1m if self.reasoning_per_1m is None else self.reasoning_per_1m


@dataclass(frozen=True)
class PricingCatalog:
    """Versioned collection of model pricing entries."""

    catalog_version: str
    effective_date: str
    entries: Tuple[ModelPricingEntry, ...]

    def resolve(self, model: str, provider: str = "") -> Optional[ModelPricingEntry]:
        """Resolve pricing by exact match first, then longest prefix match."""
        m_low = (model or "").strip().lower()
        p_low = (provider or "").strip().lower()
        if not m_low:
            return None

        # Exact (provider, model) or exact model
        for e in self.entries:
            if e.model_pattern.lower() == m_low and (not p_low or not e.provider or e.provider.lower() == p_low):
                return e

        # Longest prefix match
        matches = [
            e for e in self.entries
            if m_low.startswith(e.model_pattern.lower())
            and (not p_low or not e.provider or e.provider.lower() == p_low)
        ]
        if matches:
            return max(matches, key=lambda e: len(e.model_pattern))
        # Retry ignoring provider if provider string differed (e.g. azure_openai)
        fallback = [e for e in self.entries if m_low.startswith(e.model_pattern.lower())]
        return max(fallback, key=lambda e: len(e.model_pattern)) if fallback else None


def default_pricing_catalog() -> PricingCatalog:
    """Return a built-in versioned reference pricing catalog (USD per 1M tokens)."""
    return PricingCatalog(
        catalog_version="2026-12-v1",
        effective_date="2026-12-01",
        entries=(
            ModelPricingEntry("gpt-4o-mini", "openai", input_per_1m=0.15, output_per_1m=0.60, cached_input_per_1m=0.075),
            ModelPricingEntry("gpt-4o", "openai", input_per_1m=2.50, output_per_1m=10.00, cached_input_per_1m=1.25),
            ModelPricingEntry("o3-mini", "openai", input_per_1m=1.10, output_per_1m=4.40, cached_input_per_1m=0.55, reasoning_per_1m=4.40),
            ModelPricingEntry("claude-sonnet-4", "anthropic", input_per_1m=3.00, output_per_1m=15.00, cached_input_per_1m=0.30, cache_write_per_1m=3.75),
            ModelPricingEntry("claude-haiku-3.5", "anthropic", input_per_1m=0.80, output_per_1m=4.00, cached_input_per_1m=0.08, cache_write_per_1m=1.00),
            ModelPricingEntry("gemini-2.5-pro", "google", input_per_1m=1.25, output_per_1m=10.00, cached_input_per_1m=0.31, reasoning_per_1m=10.00),
            ModelPricingEntry("gemini-2.5-flash", "google", input_per_1m=0.15, output_per_1m=0.60, cached_input_per_1m=0.0375),
        ),
    )


@dataclass(frozen=True)
class EnrichedSpan:
    """Single OpenTelemetry span enriched with itemized GenAI USD costs."""

    trace_id: str
    span_id: str
    agent_name: str
    provider: str
    model: str
    pricing_status: str
    uncached_input_tokens: int
    cached_input_tokens: int
    cache_write_tokens: int
    reasoning_tokens: int
    output_tokens: int
    input_cost_usd: float
    cached_input_cost_usd: float
    cache_write_cost_usd: float
    reasoning_cost_usd: float
    output_cost_usd: float
    total_cost_usd: float
    cache_savings_usd: float
    duration_ms: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "agent_name": self.agent_name,
            "provider": self.provider,
            "model": self.model,
            "pricing_status": self.pricing_status,
            "uncached_input_tokens": self.uncached_input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "output_tokens": self.output_tokens,
            "input_cost_usd": round(self.input_cost_usd, 8),
            "cached_input_cost_usd": round(self.cached_input_cost_usd, 8),
            "cache_write_cost_usd": round(self.cache_write_cost_usd, 8),
            "reasoning_cost_usd": round(self.reasoning_cost_usd, 8),
            "output_cost_usd": round(self.output_cost_usd, 8),
            "total_cost_usd": round(self.total_cost_usd, 8),
            "cache_savings_usd": round(self.cache_savings_usd, 8),
            "duration_ms": round(self.duration_ms, 3),
        }


@dataclass(frozen=True)
class TraceCostRollup:
    """Per-trace aggregated cost, token, and cache savings metrics."""

    trace_id: str
    span_count: int
    unpriced_spans: int
    total_tokens: int
    total_cost_usd: float
    cache_savings_usd: float
    models_used: Tuple[str, ...]
    agents_involved: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "span_count": self.span_count,
            "unpriced_spans": self.unpriced_spans,
            "total_tokens": self.total_tokens,
            "total_cost_usd": round(self.total_cost_usd, 8),
            "cache_savings_usd": round(self.cache_savings_usd, 8),
            "models_used": list(self.models_used),
            "agents_involved": list(self.agents_involved),
        }


@dataclass(frozen=True)
class AgentCostRollup:
    """Per-agent aggregated cost and cache efficiency metrics."""

    agent_name: str
    span_count: int
    total_tokens: int
    cached_input_tokens: int
    cache_hit_ratio: float
    total_cost_usd: float
    avg_cost_per_span_usd: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_name": self.agent_name,
            "span_count": self.span_count,
            "total_tokens": self.total_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "cache_hit_ratio": round(self.cache_hit_ratio, 4),
            "total_cost_usd": round(self.total_cost_usd, 8),
            "avg_cost_per_span_usd": round(self.avg_cost_per_span_usd, 8),
        }


@dataclass(frozen=True)
class EnrichmentReport:
    """Complete OTel span cost enrichment and trace/agent FinOps rollup report."""

    catalog_version: str
    total_spans: int
    priced_spans: int
    unpriced_spans: int
    total_cost_usd: float
    total_cache_savings_usd: float
    enriched_spans: Tuple[EnrichedSpan, ...]
    trace_rollups: Dict[str, TraceCostRollup]
    agent_rollups: Dict[str, AgentCostRollup]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "catalog_version": self.catalog_version,
            "total_spans": self.total_spans,
            "priced_spans": self.priced_spans,
            "unpriced_spans": self.unpriced_spans,
            "total_cost_usd": round(self.total_cost_usd, 8),
            "total_cache_savings_usd": round(self.total_cache_savings_usd, 8),
            "enriched_spans": [s.to_dict() for s in self.enriched_spans],
            "trace_rollups": {k: v.to_dict() for k, v in self.trace_rollups.items()},
            "agent_rollups": {k: v.to_dict() for k, v in self.agent_rollups.items()},
        }


def _extract_attributes(raw_span: Dict[str, Any]) -> Dict[str, Any]:
    raw_attrs = raw_span.get("attributes")
    if isinstance(raw_attrs, dict):
        return dict(raw_attrs)
    if isinstance(raw_attrs, list):
        out: Dict[str, Any] = {}
        for item in raw_attrs:
            if not isinstance(item, dict) or "key" not in item:
                continue
            val_obj = item.get("value")
            if isinstance(val_obj, dict):
                for vt in ("stringValue", "intValue", "doubleValue", "boolValue"):
                    if vt in val_obj:
                        val = val_obj[vt]
                        if vt == "intValue":
                            val = int(val)
                        out[item["key"]] = val
                        break
            else:
                out[item["key"]] = val_obj
        return out
    return {}


def _int_attr(attrs: Dict[str, Any], *keys: str) -> int:
    for k in keys:
        if k in attrs and attrs[k] is not None:
            try:
                return max(0, int(attrs[k]))
            except (TypeError, ValueError):
                return 0
    return 0


def enrich_otel_spans(
    spans: Sequence[Dict[str, Any]],
    catalog: Optional[PricingCatalog] = None,
    cached_included_in_input: bool = True,
    reasoning_included_in_output: bool = True,
) -> EnrichmentReport:
    """Enrich OTel gen_ai.* spans with versioned USD costs and emit trace/agent rollups."""
    if not spans:
        raise OtelEnricherError("spans must not be empty.")
    cat = catalog or default_pricing_catalog()

    enriched: List[EnrichedSpan] = []
    for raw in spans:
        if not isinstance(raw, dict):
            raise OtelEnricherError("Each span must be a dict.")
        trace_id = str(raw.get("trace_id") or raw.get("traceId") or "").strip()
        span_id = str(raw.get("span_id") or raw.get("spanId") or "").strip()
        if not trace_id or not span_id:
            raise OtelEnricherError("Each span must include non-empty trace_id and span_id.")

        attrs = _extract_attributes(raw)
        provider = str(attrs.get("gen_ai.provider.name") or attrs.get("gen_ai.system") or "")
        model = str(attrs.get("gen_ai.response.model") or attrs.get("gen_ai.request.model") or "")
        agent = str(attrs.get("gen_ai.agent.name") or raw.get("name") or "default-agent")

        raw_in = _int_attr(attrs, "gen_ai.usage.input_tokens", "gen_ai.usage.prompt_tokens")
        cached_in = _int_attr(attrs, "gen_ai.usage.cache_read.input_tokens", "gen_ai.usage.cached_tokens")
        cache_write = _int_attr(attrs, "gen_ai.usage.cache_creation.input_tokens")
        raw_out = _int_attr(attrs, "gen_ai.usage.output_tokens", "gen_ai.usage.completion_tokens")
        reasoning_tok = _int_attr(attrs, "gen_ai.usage.reasoning_tokens")

        uncached_in = max(0, raw_in - cached_in) if cached_included_in_input else raw_in
        billed_out = max(0, raw_out - reasoning_tok) if reasoning_included_in_output else raw_out

        start_ns = int(raw.get("start_time_ns") or raw.get("startTimeUnixNano") or 0)
        end_ns = int(raw.get("end_time_ns") or raw.get("endTimeUnixNano") or 0)
        dur_ms = max(0.0, (end_ns - start_ns) / 1_000_000.0) if end_ns > start_ns else 0.0

        rate = cat.resolve(model, provider)
        if rate is None:
            status = "UNPRICED"
            in_usd = c_in_usd = c_wr_usd = reas_usd = out_usd = savings_usd = 0.0
        else:
            status = "PRICED"
            in_usd = (uncached_in * rate.input_per_1m) / 1_000_000.0
            c_in_usd = (cached_in * rate.cached_input_per_1m) / 1_000_000.0
            c_wr_usd = (cache_write * rate.cache_write_per_1m) / 1_000_000.0
            reas_usd = (reasoning_tok * rate.effective_reasoning_per_1m) / 1_000_000.0
            out_usd = (billed_out * rate.output_per_1m) / 1_000_000.0
            savings_usd = max(0.0, (cached_in * (rate.input_per_1m - rate.cached_input_per_1m)) / 1_000_000.0)

        total_usd = in_usd + c_in_usd + c_wr_usd + reas_usd + out_usd
        enriched.append(
            EnrichedSpan(
                trace_id=trace_id,
                span_id=span_id,
                agent_name=agent,
                provider=provider,
                model=model,
                pricing_status=status,
                uncached_input_tokens=uncached_in,
                cached_input_tokens=cached_in,
                cache_write_tokens=cache_write,
                reasoning_tokens=reasoning_tok,
                output_tokens=billed_out,
                input_cost_usd=in_usd,
                cached_input_cost_usd=c_in_usd,
                cache_write_cost_usd=c_wr_usd,
                reasoning_cost_usd=reas_usd,
                output_cost_usd=out_usd,
                total_cost_usd=total_usd,
                cache_savings_usd=savings_usd,
                duration_ms=dur_ms,
            )
        )

    by_trace: Dict[str, List[EnrichedSpan]] = {}
    by_agent: Dict[str, List[EnrichedSpan]] = {}
    for sp in enriched:
        by_trace.setdefault(sp.trace_id, []).append(sp)
        by_agent.setdefault(sp.agent_name, []).append(sp)

    trace_rollups: Dict[str, TraceCostRollup] = {}
    for tid, grp in by_trace.items():
        tot_tok = sum(
            s.uncached_input_tokens + s.cached_input_tokens + s.cache_write_tokens + s.reasoning_tokens + s.output_tokens
            for s in grp
        )
        trace_rollups[tid] = TraceCostRollup(
            trace_id=tid,
            span_count=len(grp),
            unpriced_spans=sum(1 for s in grp if s.pricing_status == "UNPRICED"),
            total_tokens=tot_tok,
            total_cost_usd=sum(s.total_cost_usd for s in grp),
            cache_savings_usd=sum(s.cache_savings_usd for s in grp),
            models_used=tuple(sorted({s.model for s in grp if s.model})),
            agents_involved=tuple(sorted({s.agent_name for s in grp})),
        )

    agent_rollups: Dict[str, AgentCostRollup] = {}
    for ag, grp in by_agent.items():
        tot_in = sum(s.uncached_input_tokens + s.cached_input_tokens for s in grp)
        tot_cached = sum(s.cached_input_tokens for s in grp)
        tot_tok = sum(
            s.uncached_input_tokens + s.cached_input_tokens + s.cache_write_tokens + s.reasoning_tokens + s.output_tokens
            for s in grp
        )
        tot_cost = sum(s.total_cost_usd for s in grp)
        agent_rollups[ag] = AgentCostRollup(
            agent_name=ag,
            span_count=len(grp),
            total_tokens=tot_tok,
            cached_input_tokens=tot_cached,
            cache_hit_ratio=(tot_cached / tot_in) if tot_in > 0 else 0.0,
            total_cost_usd=tot_cost,
            avg_cost_per_span_usd=tot_cost / len(grp),
        )

    priced_cnt = sum(1 for s in enriched if s.pricing_status == "PRICED")
    return EnrichmentReport(
        catalog_version=cat.catalog_version,
        total_spans=len(enriched),
        priced_spans=priced_cnt,
        unpriced_spans=len(enriched) - priced_cnt,
        total_cost_usd=sum(s.total_cost_usd for s in enriched),
        total_cache_savings_usd=sum(s.cache_savings_usd for s in enriched),
        enriched_spans=tuple(enriched),
        trace_rollups=trace_rollups,
        agent_rollups=agent_rollups,
    )
