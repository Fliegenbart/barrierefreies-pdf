"""
Style analysis for heading detection and semantic signal extraction.
Analyzes font sizes, positions, and formatting to infer document structure.
"""

import asyncio
from typing import Any, Optional
from dataclasses import dataclass, field
from collections import Counter
import statistics

from ...safe_logging import get_logger


logger = get_logger("styles")


@dataclass
class StyleSignals:
    """Computed style signals for a slide."""
    slide_num: int
    # Font statistics
    font_size_median: float = 0.0
    font_size_p90: float = 0.0
    font_size_min: float = 0.0
    font_size_max: float = 0.0
    # Detected semantic elements
    likely_title_shape_ids: list[int] = field(default_factory=list)
    likely_heading_runs: list[dict] = field(default_factory=list)
    likely_footer_runs: list[dict] = field(default_factory=list)
    likely_bullet_runs: list[dict] = field(default_factory=list)
    # Screenshot detection
    text_is_screenshot_like: bool = False
    screenshot_text_ratio: float = 1.0
    # Font usage
    font_families: list[str] = field(default_factory=list)
    dominant_font: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "slide_num": self.slide_num,
            "font_statistics": {
                "median": self.font_size_median,
                "p90": self.font_size_p90,
                "min": self.font_size_min,
                "max": self.font_size_max,
            },
            "likely_title_shape_ids": self.likely_title_shape_ids,
            "likely_heading_runs": self.likely_heading_runs,
            "likely_footer_runs": self.likely_footer_runs,
            "likely_bullet_runs": self.likely_bullet_runs,
            "text_is_screenshot_like": self.text_is_screenshot_like,
            "screenshot_text_ratio": self.screenshot_text_ratio,
            "font_families": self.font_families,
            "dominant_font": self.dominant_font,
        }


def _compute_percentile(values: list[float], percentile: float) -> float:
    """Compute a percentile value from a list."""
    if not values:
        return 0.0
    sorted_values = sorted(values)
    idx = int(len(sorted_values) * percentile / 100)
    idx = min(idx, len(sorted_values) - 1)
    return sorted_values[idx]


def _calculate_heading_likelihood(
    run: dict,
    font_size_median: float,
    font_size_p90: float,
    shape_bbox: dict,
    slide_height: int
) -> float:
    """
    Calculate likelihood that a text run is a heading.

    Factors:
    - Font size relative to median/p90
    - Bold formatting
    - Position (top of slide more likely)
    - Short text length
    """
    likelihood = 0.0
    font_size = run.get("font_size", 0) or 0

    # Font size factor (40% weight)
    if font_size_p90 > 0 and font_size >= font_size_p90 * 0.95:
        likelihood += 0.4
    elif font_size_median > 0 and font_size >= font_size_median * 1.3:
        likelihood += 0.3

    # Bold factor (20% weight)
    if run.get("bold", False):
        likelihood += 0.2

    # Position factor (25% weight) - top 30% of slide
    if slide_height > 0:
        shape_top = shape_bbox.get("top", 0)
        relative_position = shape_top / slide_height
        if relative_position < 0.3:
            likelihood += 0.25
        elif relative_position < 0.5:
            likelihood += 0.1

    # Text length factor (15% weight) - headings are typically short
    text = run.get("text", "")
    if len(text) < 60:
        likelihood += 0.15
    elif len(text) < 100:
        likelihood += 0.05

    return min(likelihood, 1.0)


def _is_likely_footer(
    run: dict,
    shape_bbox: dict,
    slide_height: int,
    font_size_median: float
) -> bool:
    """Check if a run is likely a footer."""
    font_size = run.get("font_size", 0) or 0

    # Position check - bottom 15% of slide
    if slide_height > 0:
        shape_bottom = shape_bbox.get("bottom", 0)
        if shape_bottom / slide_height < 0.85:
            return False

    # Font size check - smaller than median
    if font_size_median > 0 and font_size >= font_size_median:
        return False

    # Common footer patterns
    text = run.get("text", "").lower()
    footer_patterns = ["page", "seite", "©", "copyright", "confidential", "vertraulich"]
    if any(pattern in text for pattern in footer_patterns):
        return True

    return True


def _analyze_slide_styles(slide_data: dict, slide_width: int, slide_height: int) -> StyleSignals:
    """Analyze styles for a single slide."""
    slide_num = slide_data.get("slide_num", 0)
    shapes = slide_data.get("shapes", [])

    signals = StyleSignals(slide_num=slide_num)

    # Collect all font sizes and fonts
    all_font_sizes = []
    font_counter = Counter()

    for shape in shapes:
        for run in shape.get("text_runs", []):
            if font_size := run.get("font_size"):
                all_font_sizes.append(font_size)
            if font_name := run.get("font_name"):
                font_counter[font_name] += 1

    # Compute font statistics
    if all_font_sizes:
        signals.font_size_median = statistics.median(all_font_sizes)
        signals.font_size_min = min(all_font_sizes)
        signals.font_size_max = max(all_font_sizes)
        signals.font_size_p90 = _compute_percentile(all_font_sizes, 90)

    # Font analysis
    signals.font_families = list(font_counter.keys())
    if font_counter:
        signals.dominant_font = font_counter.most_common(1)[0][0]

    # Identify semantic elements
    for shape in shapes:
        shape_bbox = shape.get("bbox", {})
        shape_id = shape.get("shape_id", 0)
        is_placeholder = shape.get("is_placeholder", False)
        placeholder_type = shape.get("placeholder_type", "")

        # Title detection
        if is_placeholder and placeholder_type in ("TITLE", "CENTER_TITLE", "SUBTITLE"):
            signals.likely_title_shape_ids.append(shape_id)

        for run in shape.get("text_runs", []):
            run_info = {
                "shape_id": shape_id,
                "run_id": run.get("run_id", 0),
                "text_preview": run.get("text", "")[:50],
            }

            # Heading detection
            heading_likelihood = _calculate_heading_likelihood(
                run,
                signals.font_size_median,
                signals.font_size_p90,
                shape_bbox,
                slide_height
            )

            if heading_likelihood >= 0.6:
                signals.likely_heading_runs.append({
                    **run_info,
                    "likelihood": round(heading_likelihood, 2),
                })

            # Footer detection
            if _is_likely_footer(run, shape_bbox, slide_height, signals.font_size_median):
                signals.likely_footer_runs.append(run_info)

    # Non-placeholder title detection by position and size
    if not signals.likely_title_shape_ids:
        for shape in shapes:
            if shape.get("has_text", False):
                bbox = shape.get("bbox", {})
                # Top 20% of slide, large text
                if slide_height > 0 and bbox.get("top", 0) / slide_height < 0.2:
                    runs = shape.get("text_runs", [])
                    if runs:
                        max_font = max((r.get("font_size", 0) or 0) for r in runs)
                        if signals.font_size_p90 > 0 and max_font >= signals.font_size_p90 * 0.9:
                            signals.likely_title_shape_ids.append(shape.get("shape_id", 0))

    return signals


async def analyze_styles(pptx_data: dict[str, Any]) -> dict[int, dict]:
    """
    Analyze styles across all slides and return style signals.

    Args:
        pptx_data: Parsed PPTX data from pptx_parse

    Returns:
        Dictionary mapping slide numbers to style signals
    """
    def _sync_analyze():
        slide_width = pptx_data.get("slide_width", 0)
        slide_height = pptx_data.get("slide_height", 0)
        slides = pptx_data.get("slides", [])

        result = {}
        for slide_data in slides:
            signals = _analyze_slide_styles(slide_data, slide_width, slide_height)
            result[signals.slide_num] = signals.to_dict()

        return result

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _sync_analyze)

    logger.info(f"Analyzed styles for {len(result)} slides")
    return result


def compare_text_sources(pptx_text: str, ocr_text: str) -> tuple[float, bool]:
    """
    Compare PPTX extracted text with OCR text to detect screenshots.

    Returns:
        Tuple of (similarity_ratio, is_screenshot_like)
    """
    from difflib import SequenceMatcher

    if not pptx_text and not ocr_text:
        return 1.0, False

    if not pptx_text and ocr_text:
        # No text in PPTX but OCR found text -> likely screenshot
        return 0.0, True

    if pptx_text and not ocr_text:
        return 0.0, False

    # Normalize texts
    pptx_normalized = " ".join(pptx_text.lower().split())
    ocr_normalized = " ".join(ocr_text.lower().split())

    # Calculate similarity
    ratio = SequenceMatcher(None, pptx_normalized, ocr_normalized).ratio()

    # If ratio is low (<0.5), the text sources differ significantly
    # This suggests the slide contains screenshot/image-based text
    is_screenshot_like = ratio < 0.5 and len(ocr_text) > 20

    return ratio, is_screenshot_like
