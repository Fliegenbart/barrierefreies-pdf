"""
Layout analysis and reading order heuristics.
Combines z-order, spatial clustering, and style signals to determine reading order.
"""

import asyncio
from typing import Any, Optional
from dataclasses import dataclass, field

from ...safe_logging import get_logger
from .normalize import (
    normalize_bbox,
    cluster_by_columns,
    sort_reading_order,
    calculate_iou_normalized,
)


logger = get_logger("layout")


@dataclass
class LayoutBlock:
    """A block in the layout analysis."""
    block_id: str
    bbox_n: list[int]
    z_order: Optional[int]
    text_preview: str
    is_title: bool = False
    is_heading: bool = False
    column: int = 0
    reading_order: int = 0
    role_hint: Optional[str] = None  # "title", "heading", "body", "footer", "caption"


@dataclass
class LayoutResult:
    """Result of layout analysis."""
    slide_num: int
    reading_order: list[str]  # Block IDs in reading order
    blocks: dict[str, LayoutBlock] = field(default_factory=dict)
    confidence: float = 0.0
    columns_count: int = 1
    has_grid: bool = False
    has_overlays: bool = False
    layout_type: str = "standard"  # "standard", "multi_column", "complex", "chaotic"

    def to_dict(self) -> dict:
        return {
            "slide_num": self.slide_num,
            "reading_order": self.reading_order,
            "blocks": {k: {
                "block_id": v.block_id,
                "bbox_n": v.bbox_n,
                "z_order": v.z_order,
                "text_preview": v.text_preview,
                "is_title": v.is_title,
                "is_heading": v.is_heading,
                "column": v.column,
                "reading_order": v.reading_order,
                "role_hint": v.role_hint,
            } for k, v in self.blocks.items()},
            "confidence": self.confidence,
            "columns_count": self.columns_count,
            "has_grid": self.has_grid,
            "has_overlays": self.has_overlays,
            "layout_type": self.layout_type,
        }


def _detect_overlaps(blocks: list[dict]) -> list[tuple[str, str]]:
    """Detect overlapping blocks."""
    overlaps = []

    for i, b1 in enumerate(blocks):
        for j, b2 in enumerate(blocks[i + 1:], i + 1):
            iou = calculate_iou_normalized(b1["bbox_n"], b2["bbox_n"])
            if iou > 0.1:  # 10% overlap threshold
                overlaps.append((b1["block_id"], b2["block_id"]))

    return overlaps


def _assign_roles(
    blocks: list[dict],
    style_signals: dict
) -> dict[str, str]:
    """Assign semantic roles based on position and style signals."""
    roles = {}

    title_ids = set(style_signals.get("likely_title_shape_ids", []))
    heading_runs = {
        h["shape_id"]: h["likelihood"]
        for h in style_signals.get("likely_heading_runs", [])
    }
    footer_runs = {f["shape_id"] for f in style_signals.get("likely_footer_runs", [])}

    for block in blocks:
        block_id = block["block_id"]
        shape_id = block.get("shape_id")

        if block.get("is_title") or shape_id in title_ids:
            roles[block_id] = "title"
        elif block.get("is_heading") or shape_id in heading_runs:
            roles[block_id] = "heading"
        elif shape_id in footer_runs:
            roles[block_id] = "footer"
        elif block.get("bbox_n", [0, 0, 0, 0])[3] > 900:  # Bottom 10%
            roles[block_id] = "footer"
        else:
            roles[block_id] = "body"

    return roles


def _compute_reading_order(
    blocks: list[dict],
    roles: dict[str, str],
    overlaps: list[tuple[str, str]]
) -> tuple[list[str], float]:
    """
    Compute reading order using heuristics.

    Strategy:
    1. Title blocks first
    2. Heading blocks by position
    3. Body blocks by column + y-position
    4. Footer blocks last
    5. Use z-order as tiebreaker for overlapping elements

    Returns:
        Tuple of (ordered block ids, confidence score)
    """
    if not blocks:
        return [], 1.0

    # Separate by role
    titles = [b for b in blocks if roles.get(b["block_id"]) == "title"]
    headings = [b for b in blocks if roles.get(b["block_id"]) == "heading"]
    bodies = [b for b in blocks if roles.get(b["block_id"]) == "body"]
    footers = [b for b in blocks if roles.get(b["block_id"]) == "footer"]

    ordered = []
    confidence = 1.0

    # Add titles first (sorted by y-position)
    titles.sort(key=lambda b: (b["bbox_n"][1], b["bbox_n"][0]))
    ordered.extend(b["block_id"] for b in titles)

    # Process headings and bodies together spatially
    content_blocks = headings + bodies

    if content_blocks:
        # Get bboxes for sorting
        bboxes = [b["bbox_n"] for b in content_blocks]

        # Detect columns
        columns = cluster_by_columns(bboxes, threshold=150)
        num_columns = max(columns) + 1 if columns else 1

        # Sort by reading order
        sorted_indices = sort_reading_order(bboxes, column_threshold=150, line_threshold=50)

        for idx in sorted_indices:
            block = content_blocks[idx]
            # If heading, check if it should precede nearby body text
            ordered.append(block["block_id"])

    # Add footers last
    footers.sort(key=lambda b: (b["bbox_n"][1], b["bbox_n"][0]))
    ordered.extend(b["block_id"] for b in footers)

    # Adjust confidence based on complexity
    if overlaps:
        confidence -= 0.1 * min(len(overlaps), 5)  # Penalize for overlaps

    if len(content_blocks) > 15:
        confidence -= 0.1  # Complex slides are harder

    return ordered, max(0.0, confidence)


async def analyze_layout(evidence_pack: dict) -> dict:
    """
    Analyze the layout of a slide and determine reading order.

    Args:
        evidence_pack: Evidence pack for the slide

    Returns:
        Layout analysis result
    """
    def _sync_analyze():
        slide_num = evidence_pack.get("slide_num", 0)
        blocks_data = evidence_pack.get("blocks", [])
        style_signals = evidence_pack.get("style_signals", {})

        # Convert to LayoutBlocks
        blocks = []
        for block_data in blocks_data:
            block = LayoutBlock(
                block_id=block_data["block_id"],
                bbox_n=block_data.get("bbox_n", [0, 0, 0, 0]),
                z_order=block_data.get("z_order"),
                text_preview=block_data.get("text", "")[:50],
                is_title=block_data.get("is_title", False),
                is_heading=block_data.get("is_heading", False),
            )
            blocks.append(block)

        # Convert back to dicts for processing
        block_dicts = [
            {
                "block_id": b.block_id,
                "bbox_n": b.bbox_n,
                "z_order": b.z_order,
                "text_preview": b.text_preview,
                "is_title": b.is_title,
                "is_heading": b.is_heading,
                "shape_id": next(
                    (bd.get("shape_id") for bd in blocks_data if bd["block_id"] == b.block_id),
                    None
                ),
            }
            for b in blocks
        ]

        # Detect overlaps
        overlaps = _detect_overlaps(block_dicts)

        # Assign roles
        roles = _assign_roles(block_dicts, style_signals)

        # Compute reading order
        reading_order, confidence = _compute_reading_order(block_dicts, roles, overlaps)

        # Detect columns
        bboxes = [b["bbox_n"] for b in block_dicts]
        columns = cluster_by_columns(bboxes, threshold=150) if bboxes else []
        columns_count = max(columns) + 1 if columns else 1

        # Determine layout type
        if overlaps and len(overlaps) > 3:
            layout_type = "chaotic"
        elif columns_count > 2:
            layout_type = "multi_column"
        elif columns_count == 2:
            layout_type = "two_column"
        else:
            layout_type = "standard"

        # Build result
        result_blocks = {}
        for i, block_id in enumerate(reading_order):
            block_data = next((b for b in block_dicts if b["block_id"] == block_id), None)
            if block_data:
                result_blocks[block_id] = LayoutBlock(
                    block_id=block_id,
                    bbox_n=block_data["bbox_n"],
                    z_order=block_data.get("z_order"),
                    text_preview=block_data.get("text_preview", ""),
                    is_title=block_data.get("is_title", False),
                    is_heading=block_data.get("is_heading", False),
                    column=columns[block_dicts.index(block_data)] if columns else 0,
                    reading_order=i,
                    role_hint=roles.get(block_id),
                )

        result = LayoutResult(
            slide_num=slide_num,
            reading_order=reading_order,
            blocks=result_blocks,
            confidence=confidence,
            columns_count=columns_count,
            has_grid=columns_count > 1,
            has_overlays=len(overlaps) > 0,
            layout_type=layout_type,
        )

        return result.to_dict()

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _sync_analyze)

    logger.debug(
        f"Layout analyzed for slide {result['slide_num']}: "
        f"confidence={result['confidence']:.2f}, type={result['layout_type']}"
    )

    return result
