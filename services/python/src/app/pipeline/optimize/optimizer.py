"""
Post-processing optimizer for VLM output.
Applies rules, merges tables, handles artifacts.
"""

import asyncio
from typing import Any

from ...safe_logging import get_logger
from .rules import apply_optimization_rules
from .tables import detect_continuation_tables, merge_tables


logger = get_logger("optimizer")


async def optimize_slides(
    slides: dict[int, dict],
    pptx_data: dict
) -> dict[int, dict]:
    """
    Optimize all slides after VLM analysis.

    Applies:
    - Optimization rules (cleanup, normalization)
    - Table continuation detection and merging
    - Artifact handling
    - Reading order validation

    Args:
        slides: Dictionary mapping slide numbers to VLM results
        pptx_data: Original PPTX data for reference

    Returns:
        Dictionary of optimized slide data
    """
    def _sync_optimize():
        optimized = {}

        # First pass: apply rules to each slide
        for slide_num, slide_data in slides.items():
            if slide_data is None:
                continue
            optimized[slide_num] = apply_optimization_rules(slide_data, pptx_data)

        # Second pass: detect and merge continuation tables
        table_merges = detect_continuation_tables(optimized)

        if table_merges:
            logger.info(f"Detected {len(table_merges)} table continuations")
            optimized = merge_tables(optimized, table_merges)

        # Third pass: validate reading order consistency
        for slide_num, slide_data in optimized.items():
            reading_order = slide_data.get("reading_order", [])
            content_ids = _collect_content_ids(slide_data)

            # Ensure all content is in reading order
            missing = [cid for cid in content_ids if cid not in reading_order]
            if missing:
                reading_order.extend(missing)
                slide_data["reading_order"] = reading_order
                slide_data.setdefault("warnings", []).append(
                    f"Added {len(missing)} items to reading order"
                )

        return optimized

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _sync_optimize)

    logger.info(f"Optimized {len(result)} slides")
    return result


def _collect_content_ids(slide_data: dict) -> list[str]:
    """Collect all content IDs from a slide."""
    ids = []

    if slide_data.get("title"):
        ids.append("title")

    for i, _ in enumerate(slide_data.get("content_blocks", [])):
        ids.append(f"block_{i}")

    for i, _ in enumerate(slide_data.get("figures", [])):
        ids.append(f"figure_{i}")

    for i, _ in enumerate(slide_data.get("tables", [])):
        ids.append(f"table_{i}")

    return ids
