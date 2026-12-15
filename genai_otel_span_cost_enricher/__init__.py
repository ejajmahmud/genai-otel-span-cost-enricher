"""GenAI OTel Span Cost Enricher: OpenTelemetry gen_ai.* pricing and trace/agent rollups."""
from .core import (
    AgentCostRollup,
    EnrichedSpan,
    EnrichmentReport,
    ModelPricingEntry,
    OtelEnricherError,
    PricingCatalog,
    TraceCostRollup,
    default_pricing_catalog,
    enrich_otel_spans,
)

__version__ = "0.1.0"
__all__ = [
    "AgentCostRollup",
    "EnrichedSpan",
    "EnrichmentReport",
    "ModelPricingEntry",
    "OtelEnricherError",
    "PricingCatalog",
    "TraceCostRollup",
    "default_pricing_catalog",
    "enrich_otel_spans",
]
