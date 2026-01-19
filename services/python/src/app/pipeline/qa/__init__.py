"""Quality assurance modules."""

from .checks import QAIssue, QAChecker, run_qa_checks
from .verapdf_map import (
    MappedError,
    map_verapdf_errors,
    group_errors_by_repair,
    prioritize_repairs,
)
from .repair import repair_from_errors
from .scoring import AccessibilityScore, calculate_score, generate_score_report

__all__ = [
    "QAIssue",
    "QAChecker",
    "run_qa_checks",
    "MappedError",
    "map_verapdf_errors",
    "group_errors_by_repair",
    "prioritize_repairs",
    "repair_from_errors",
    "AccessibilityScore",
    "calculate_score",
    "generate_score_report",
]
