"""Token-based cost tracking for LLM calls."""

from dataclasses import dataclass
from typing import Dict


@dataclass
class ModelPricing:
    """Pricing for a model in dollars per million tokens."""

    input_price_per_1m: float
    output_price_per_1m: float


# Model pricing tables (source: OpenRouter / official pricing)
MODEL_PRICING: Dict[str, ModelPricing] = {
    "deepseek-v3": ModelPricing(0.27, 1.10),
    "deepseek-r1": ModelPricing(0.27, 1.10),
    "qwen": ModelPricing(0.5, 1.5),
    "gpt-4o": ModelPricing(2.5, 10.0),
}


@dataclass
class CostTracker:
    """Tracks total cost across LLM calls."""

    total: float = 0.0

    def add(self, tokens_in: int, tokens_out: int, model: str) -> None:
        """Add cost for a LLM call."""
        pricing = MODEL_PRICING.get(model, ModelPricing(0.5, 1.5))
        self.total += (
            tokens_in * pricing.input_price_per_1m / 1_000_000
            + tokens_out * pricing.output_price_per_1m / 1_000_000
        )

    def reset(self) -> None:
        """Reset cost counter."""
        self.total = 0.0
