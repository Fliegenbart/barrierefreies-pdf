"""Optimization modules."""

from .optimizer import optimize_slides
from .rules import apply_optimization_rules
from .tables import (
    detect_continuation_tables,
    merge_tables,
    validate_table_structure,
    ensure_table_hygiene,
)

__all__ = [
    "optimize_slides",
    "apply_optimization_rules",
    "detect_continuation_tables",
    "merge_tables",
    "validate_table_structure",
    "ensure_table_hygiene",
]
