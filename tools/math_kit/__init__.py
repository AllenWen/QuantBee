"""Single source of truth for QuantBee's operating metrics and valuation math.

All public functions accept plain dictionaries/lists and return JSON-serialisable
dictionaries.  See README.md and AGENTS.md for the field-level contract.
"""

from .metrics import operating_metrics
from .valuation import (
    ENGINE_VERSION,
    SPECIAL_INDUSTRIES,
    ValuationError,
    compute_valuation,
    dcf,
    epv,
    equity_bridge,
    margin_of_safety,
    reverse_valuation,
    simple_equity_value,
)

__all__ = [
    "ENGINE_VERSION",
    "SPECIAL_INDUSTRIES",
    "ValuationError",
    "compute_valuation",
    "dcf",
    "epv",
    "equity_bridge",
    "margin_of_safety",
    "operating_metrics",
    "reverse_valuation",
    "simple_equity_value",
]
