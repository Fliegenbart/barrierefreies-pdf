"""
Evidence Pack Builder - Combines PPTX data with OCR results.
Normalizes bounding boxes to 0..1000 scale for consistent VLM input.
"""

import asyncio
from pathlib import Path
from typing import Any, Optional
from dataclasses import dataclass, field

from ...safe_logging import get_logger
from ..analysis.normalize import normalize_bbox, BBoxNormalized


logger = get_logger("evidence_pack")


@dataclass
class EvidenceBlock:
    """A unified evidence block combining PPTX and OCR data."""
    block_id: str
    source: str  # "pptx", "ocr", "both"
    text: str
    bbox_px: list[int]
    bbox_n: list[int]  # Normalized 0..1000
    confidence: float
    # PPTX-specific
    shape_id: Optional[int] = None
    shape_type: Optional[str] = None
    z_order: Optional[int] = None
    is_title: bool = False
    is_heading: bool = False
    heading_likelihood: float = 0.0
    font_size: Optional[float] = None
    bold: bool = False
    # OCR-specific
    ocr_block_id: Optional[int] = None

    def to_dict(self) -> dict:
        return {
            "block_id": self.block_id,
            "source": self.source,
            "text": self.text,
            "bbox_px": self.bbox_px,
            "bbox_n": self.bbox_n,
            "confidence": self.confidence,
            "shape_id": self.shape_id,
            "shape_type": self.shape_type,
            "z_order": self.z_order,
            "is_title": self.is_title,
            "is_heading": self.is_heading,
            "heading_likelihood": self.heading_likelihood,
            "font_size": self.font_size,
            "bold": self.bold,
            "ocr_block_id": self.ocr_block_id,
        }


@dataclass
class EvidencePack:
    """Complete evidence for a single slide."""
    slide_num: int
    image_width: int
    image_height: int
    pptx_width: int
    pptx_height: int
    blocks: list[EvidenceBlock] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    charts: list[dict] = field(default_factory=list)
    notes: str = ""
    style_signals: dict = field(default_factory=dict)
    text_is_screenshot_like: bool = False
    screenshot_text_ratio: float = 1.0
    png_path: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "slide_num": self.slide_num,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "pptx_width": self.pptx_width,
            "pptx_height": self.pptx_height,
            "blocks": [b.to_dict() for b in self.blocks],
            "tables": self.tables,
            "charts": self.charts,
            "notes": self.notes,
            "style_signals": self.style_signals,
            "text_is_screenshot_like": self.text_is_screenshot_like,
            "screenshot_text_ratio": self.screenshot_text_ratio,
            "png_path": self.png_path,
        }


def _emu_to_px(emu: int, dpi: int = 96) -> int:
    """Convert EMUs to pixels."""
    # 1 inch = 914400 EMUs
    return int(emu / 914400 * dpi)


def _pptx_bbox_to_px(
    bbox: dict,
    pptx_width: int,
    pptx_height: int,
    image_width: int,
    image_height: int
) -> list[int]:
    """Convert PPTX bbox (EMUs) to pixel coordinates."""
    scale_x = image_width / pptx_width if pptx_width > 0 else 1
    scale_y = image_height / pptx_height if pptx_height > 0 else 1

    left = int(bbox.get("left", 0) * scale_x)
    top = int(bbox.get("top", 0) * scale_y)
    right = int(bbox.get("right", 0) * scale_x)
    bottom = int(bbox.get("bottom", 0) * scale_y)

    return [left, top, right, bottom]


def _match_ocr_to_pptx(
    ocr_blocks: list[dict],
    pptx_shapes: list[dict],
    image_width: int,
    image_height: int,
    pptx_width: int,
    pptx_height: int
) -> dict[int, int]:
    """
    Match OCR blocks to PPTX shapes by spatial overlap.

    Returns:
        Dictionary mapping OCR block_id to PPTX shape_id
    """
    from difflib import SequenceMatcher

    matches = {}

    for ocr_block in ocr_blocks:
        ocr_bbox = ocr_block.get("bbox_px", [0, 0, 0, 0])
        ocr_text = ocr_block.get("text", "").strip().lower()
        ocr_id = ocr_block.get("block_id", -1)

        best_match = None
        best_score = 0

        for shape in pptx_shapes:
            if not shape.get("has_text", False):
                continue

            shape_bbox = _pptx_bbox_to_px(
                shape.get("bbox", {}),
                pptx_width, pptx_height,
                image_width, image_height
            )

            # Calculate IoU
            iou = _calculate_iou(ocr_bbox, shape_bbox)

            # Also compare text
            shape_text = " ".join(
                run.get("text", "") for run in shape.get("text_runs", [])
            ).strip().lower()

            text_sim = SequenceMatcher(None, ocr_text, shape_text).ratio()

            # Combined score
            score = iou * 0.4 + text_sim * 0.6

            if score > best_score and score > 0.3:
                best_score = score
                best_match = shape.get("shape_id")

        if best_match is not None:
            matches[ocr_id] = best_match

    return matches


def _calculate_iou(box1: list[int], box2: list[int]) -> float:
    """Calculate Intersection over Union of two boxes."""
    x1 = max(box1[0], box2[0])
    y1 = max(box1[1], box2[1])
    x2 = min(box1[2], box2[2])
    y2 = min(box1[3], box2[3])

    if x2 <= x1 or y2 <= y1:
        return 0.0

    intersection = (x2 - x1) * (y2 - y1)
    area1 = (box1[2] - box1[0]) * (box1[3] - box1[1])
    area2 = (box2[2] - box2[0]) * (box2[3] - box2[1])
    union = area1 + area2 - intersection

    return intersection / union if union > 0 else 0.0


async def build_evidence_pack(
    slide_num: int,
    pptx_data: dict,
    ocr_result: dict,
    png_path: Optional[Path] = None
) -> dict:
    """
    Build an evidence pack combining PPTX and OCR data.

    Args:
        slide_num: Slide number (1-indexed)
        pptx_data: Full PPTX parsed data
        ocr_result: OCR result for this slide
        png_path: Path to slide PNG

    Returns:
        Evidence pack dictionary
    """
    def _sync_build():
        # Get slide-specific data
        slides = pptx_data.get("slides", [])
        slide_data = None
        for s in slides:
            if s.get("slide_num") == slide_num:
                slide_data = s
                break

        if not slide_data:
            raise ValueError(f"Slide {slide_num} not found in PPTX data")

        # Get dimensions
        pptx_width = pptx_data.get("slide_width", 0)
        pptx_height = pptx_data.get("slide_height", 0)
        image_width = ocr_result.get("image_width", 0)
        image_height = ocr_result.get("image_height", 0)

        # Get style signals
        style_signals = pptx_data.get("style_signals", {}).get(slide_num, {})
        title_shape_ids = set(style_signals.get("likely_title_shape_ids", []))
        heading_runs = {
            (h["shape_id"], h["run_id"]): h["likelihood"]
            for h in style_signals.get("likely_heading_runs", [])
        }

        # Build blocks from PPTX shapes
        blocks = []
        block_counter = 0

        for shape in slide_data.get("shapes", []):
            shape_id = shape.get("shape_id")
            if not shape.get("has_text", False):
                continue

            bbox = shape.get("bbox", {})
            bbox_px = _pptx_bbox_to_px(
                bbox, pptx_width, pptx_height,
                image_width, image_height
            )
            bbox_n = normalize_bbox(bbox_px, image_width, image_height)

            for run in shape.get("text_runs", []):
                text = run.get("text", "").strip()
                if not text:
                    continue

                run_id = run.get("run_id", 0)
                heading_like = heading_runs.get((shape_id, run_id), 0.0)

                block = EvidenceBlock(
                    block_id=f"pptx_{block_counter}",
                    source="pptx",
                    text=text,
                    bbox_px=bbox_px,
                    bbox_n=bbox_n,
                    confidence=1.0,  # PPTX text is reliable
                    shape_id=shape_id,
                    shape_type=shape.get("shape_type"),
                    z_order=shape.get("z_order"),
                    is_title=shape_id in title_shape_ids,
                    is_heading=heading_like >= 0.6,
                    heading_likelihood=heading_like,
                    font_size=run.get("font_size"),
                    bold=run.get("bold", False),
                )
                blocks.append(block)
                block_counter += 1

        # Match OCR blocks to PPTX shapes
        ocr_blocks = ocr_result.get("blocks", [])
        ocr_matches = _match_ocr_to_pptx(
            ocr_blocks, slide_data.get("shapes", []),
            image_width, image_height,
            pptx_width, pptx_height
        )

        # Add unmatched OCR blocks (likely screenshot text)
        matched_ocr_ids = set(ocr_matches.keys())

        for ocr_block in ocr_blocks:
            ocr_id = ocr_block.get("block_id", -1)
            if ocr_id in matched_ocr_ids:
                # Update existing PPTX block with OCR data
                # (can be used to validate or supplement)
                continue

            # Unmatched OCR - likely text from screenshots
            bbox_px = ocr_block.get("bbox_px", [0, 0, 0, 0])
            bbox_n = normalize_bbox(bbox_px, image_width, image_height)

            block = EvidenceBlock(
                block_id=f"ocr_{ocr_id}",
                source="ocr",
                text=ocr_block.get("text", ""),
                bbox_px=bbox_px,
                bbox_n=bbox_n,
                confidence=ocr_block.get("confidence", 0.5),
                ocr_block_id=ocr_id,
            )
            blocks.append(block)

        # Detect screenshot-like content
        pptx_text = pptx_data.get("all_text_concat", "")
        ocr_text = ocr_result.get("full_text", "")

        from .styles import compare_text_sources
        ratio, is_screenshot = compare_text_sources(pptx_text, ocr_text)

        # Build evidence pack
        pack = EvidencePack(
            slide_num=slide_num,
            image_width=image_width,
            image_height=image_height,
            pptx_width=pptx_width,
            pptx_height=pptx_height,
            blocks=blocks,
            tables=slide_data.get("tables", []),
            charts=slide_data.get("charts", []),
            notes=slide_data.get("notes", ""),
            style_signals=style_signals,
            text_is_screenshot_like=is_screenshot,
            screenshot_text_ratio=ratio,
            png_path=str(png_path) if png_path else None,
        )

        return pack.to_dict()

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _sync_build)

    logger.debug(f"Built evidence pack for slide {slide_num}: {len(result['blocks'])} blocks")
    return result
