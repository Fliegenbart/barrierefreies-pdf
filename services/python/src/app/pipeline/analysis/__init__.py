"""Analysis modules for layout and VLM processing."""

from .normalize import (
    normalize_bbox,
    denormalize_bbox,
    calculate_iou_normalized,
    cluster_by_columns,
    sort_reading_order,
)
from .layout import analyze_layout
from .vlm_qwen import analyze_slide_vlm, warmup_model, shutdown_model
from .slide_model import SlideModel, validate_slide_model, create_empty_slide
from .prompts import (
    OBSERVATION_PROMPT,
    SEMANTIC_PROMPT,
    ORDER_ONLY_PROMPT,
    CHART_DESCRIPTION_PROMPT,
    REPAIR_PROMPT,
)

__all__ = [
    "normalize_bbox",
    "denormalize_bbox",
    "calculate_iou_normalized",
    "cluster_by_columns",
    "sort_reading_order",
    "analyze_layout",
    "analyze_slide_vlm",
    "warmup_model",
    "shutdown_model",
    "SlideModel",
    "validate_slide_model",
    "create_empty_slide",
    "OBSERVATION_PROMPT",
    "SEMANTIC_PROMPT",
    "ORDER_ONLY_PROMPT",
    "CHART_DESCRIPTION_PROMPT",
    "REPAIR_PROMPT",
]
