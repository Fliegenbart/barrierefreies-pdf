"""
Optimization rules for slide content cleanup and normalization.
"""

import re
from typing import Any

from ...safe_logging import get_logger


logger = get_logger("optimizer.rules")


def apply_optimization_rules(slide_data: dict, pptx_data: dict) -> dict:
    """
    Apply all optimization rules to a slide.

    Args:
        slide_data: VLM analysis result for a slide
        pptx_data: Original PPTX data

    Returns:
        Optimized slide data
    """
    result = slide_data.copy()

    # Rule 1: Clean up text content
    result = _rule_clean_text(result)

    # Rule 2: Normalize heading levels
    result = _rule_normalize_headings(result)

    # Rule 3: Handle decorative elements
    result = _rule_handle_decoratives(result)

    # Rule 4: Validate evidence references
    result = _rule_validate_evidence(result, pptx_data)

    # Rule 5: Clean up empty content
    result = _rule_remove_empty(result)

    # Rule 6: Normalize language codes
    result = _rule_normalize_language(result)

    return result


def _rule_clean_text(slide_data: dict) -> dict:
    """Clean up text content (whitespace, special chars)."""
    def clean(text: str) -> str:
        if not text:
            return text
        # Normalize whitespace
        text = re.sub(r'\s+', ' ', text).strip()
        # Remove control characters
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)
        return text

    # Clean title
    if title := slide_data.get("title"):
        if isinstance(title, dict):
            title["text"] = clean(title.get("text", ""))
        elif isinstance(title, str):
            slide_data["title"] = {"text": clean(title), "evidence_refs": []}

    # Clean content blocks
    for block in slide_data.get("content_blocks", []):
        if text := block.get("text"):
            block["text"] = clean(text)
        if items := block.get("items"):
            block["items"] = [clean(item) for item in items]

    # Clean table cells
    for table in slide_data.get("tables", []):
        table["headers"] = [clean(h) for h in table.get("headers", [])]
        table["rows"] = [
            [clean(cell) for cell in row]
            for row in table.get("rows", [])
        ]
        if caption := table.get("caption"):
            table["caption"] = clean(caption)

    return slide_data


def _rule_normalize_headings(slide_data: dict) -> dict:
    """Ensure heading levels are consistent."""
    blocks = slide_data.get("content_blocks", [])

    current_level = 1  # Start after title (h1)
    for block in blocks:
        if block.get("type") == "heading":
            level = block.get("level", 2)

            # Don't skip levels (e.g., h2 -> h4)
            if level > current_level + 1:
                block["level"] = current_level + 1
                slide_data.setdefault("warnings", []).append(
                    f"Adjusted heading level from {level} to {current_level + 1}"
                )

            current_level = block.get("level", 2)

    return slide_data


def _rule_handle_decoratives(slide_data: dict) -> dict:
    """Handle decorative elements appropriately."""
    figures = slide_data.get("figures", [])

    decorative_patterns = [
        r"logo",
        r"background",
        r"border",
        r"divider",
        r"bullet\s*point",
        r"icon",
        r"decoration",
    ]

    for figure in figures:
        alt_text = figure.get("alt_text", "").lower()
        fig_type = figure.get("type", "").lower()

        # Check if likely decorative
        is_decorative = figure.get("is_decorative", False)

        if not is_decorative:
            for pattern in decorative_patterns:
                if re.search(pattern, alt_text) or re.search(pattern, fig_type):
                    figure["is_decorative"] = True
                    figure["alt_text"] = ""  # Decoratives should have empty alt
                    break

        # Ensure decoratives have empty alt
        if figure.get("is_decorative"):
            figure["alt_text"] = ""

    return slide_data


def _rule_validate_evidence(slide_data: dict, pptx_data: dict) -> dict:
    """Validate that evidence references exist."""
    # Collect valid evidence IDs
    valid_ids = set()

    for slide in pptx_data.get("slides", []):
        for shape in slide.get("shapes", []):
            valid_ids.add(f"pptx:{shape.get('shape_id')}")
            for run in shape.get("text_runs", []):
                valid_ids.add(f"pptx:{shape.get('shape_id')}:{run.get('run_id')}")

        for chart in slide.get("charts", []):
            valid_ids.add(f"chart:{chart.get('chart_id')}")

    # OCR IDs are dynamically generated, so we allow all ocr:* refs

    def validate_refs(refs: list[str]) -> list[str]:
        validated = []
        for ref in refs:
            if ref.startswith("ocr:") or ref in valid_ids:
                validated.append(ref)
        return validated

    # Validate title refs
    if title := slide_data.get("title"):
        if isinstance(title, dict):
            title["evidence_refs"] = validate_refs(title.get("evidence_refs", []))

    # Validate content blocks
    for block in slide_data.get("content_blocks", []):
        block["evidence_refs"] = validate_refs(block.get("evidence_refs", []))

    # Validate figures
    for figure in slide_data.get("figures", []):
        figure["evidence_refs"] = validate_refs(figure.get("evidence_refs", []))

    # Validate tables
    for table in slide_data.get("tables", []):
        table["evidence_refs"] = validate_refs(table.get("evidence_refs", []))

    return slide_data


def _rule_remove_empty(slide_data: dict) -> dict:
    """Remove empty content blocks."""
    # Remove empty content blocks
    blocks = slide_data.get("content_blocks", [])
    slide_data["content_blocks"] = [
        b for b in blocks
        if b.get("text") or b.get("items")
    ]

    # Remove empty tables
    tables = slide_data.get("tables", [])
    slide_data["tables"] = [
        t for t in tables
        if t.get("headers") or t.get("rows")
    ]

    return slide_data


def _rule_normalize_language(slide_data: dict) -> dict:
    """Normalize language codes."""
    lang = slide_data.get("language", "de")

    # Map common variants
    lang_map = {
        "german": "de",
        "deutsch": "de",
        "english": "en",
        "englisch": "en",
        "de-de": "de",
        "en-us": "en",
        "en-gb": "en",
    }

    slide_data["language"] = lang_map.get(lang.lower(), lang.lower()[:2])

    return slide_data
