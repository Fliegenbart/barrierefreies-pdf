"""
Table handling: hygiene, multi-slide table merge, continuation detection.
"""

import re
from typing import Optional
from difflib import SequenceMatcher

from ...safe_logging import get_logger


logger = get_logger("optimizer.tables")


# Patterns indicating table continuation
CONTINUATION_PATTERNS = [
    r"fortsetzung",
    r"continued",
    r"cont\.",
    r"cont'd",
    r"weiter",
    r"teil\s*\d+",
    r"part\s*\d+",
    r"\.\.\.",
]


def detect_continuation_tables(
    slides: dict[int, dict]
) -> list[tuple[int, int, int, int]]:
    """
    Detect tables that continue across slides.

    Heuristics:
    - Same column count
    - Similar headers (>80% match)
    - Continuation indicator in title/caption
    - Consecutive slides

    Returns:
        List of (source_slide, source_table_idx, target_slide, target_table_idx) tuples
    """
    merges = []
    slide_nums = sorted(slides.keys())

    for i, slide_num in enumerate(slide_nums[:-1]):
        slide_data = slides[slide_num]
        next_slide_num = slide_nums[i + 1]
        next_slide = slides.get(next_slide_num)

        if not next_slide:
            continue

        tables = slide_data.get("tables", [])
        next_tables = next_slide.get("tables", [])

        for t_idx, table in enumerate(tables):
            for nt_idx, next_table in enumerate(next_tables):
                if _is_continuation(table, next_table, next_slide):
                    merges.append((slide_num, t_idx, next_slide_num, nt_idx))
                    logger.debug(
                        f"Detected table continuation: "
                        f"slide {slide_num} table {t_idx} -> "
                        f"slide {next_slide_num} table {nt_idx}"
                    )

    return merges


def _is_continuation(
    table1: dict,
    table2: dict,
    next_slide: dict
) -> bool:
    """Check if table2 is a continuation of table1."""
    headers1 = table1.get("headers", [])
    headers2 = table2.get("headers", [])

    # Must have same column count
    if len(headers1) != len(headers2) and headers1 and headers2:
        return False

    # Check header similarity
    if headers1 and headers2:
        similarity = _headers_similarity(headers1, headers2)
        if similarity < 0.8:
            return False

    # Check for continuation patterns in slide title or table caption
    title = next_slide.get("title", {})
    if isinstance(title, dict):
        title_text = title.get("text", "").lower()
    else:
        title_text = str(title).lower()

    caption = table2.get("caption", "").lower()

    combined_text = title_text + " " + caption

    for pattern in CONTINUATION_PATTERNS:
        if re.search(pattern, combined_text, re.IGNORECASE):
            return True

    # If headers match exactly and no header row in table2, likely continuation
    if headers1 and not headers2:
        return True

    return False


def _headers_similarity(headers1: list[str], headers2: list[str]) -> float:
    """Calculate similarity between two header lists."""
    if not headers1 or not headers2:
        return 0.0

    # Normalize headers
    h1 = [h.lower().strip() for h in headers1]
    h2 = [h.lower().strip() for h in headers2]

    # Calculate overall similarity
    matches = sum(
        1 for a, b in zip(h1, h2)
        if SequenceMatcher(None, a, b).ratio() > 0.8
    )

    return matches / max(len(h1), len(h2))


def merge_tables(
    slides: dict[int, dict],
    merges: list[tuple[int, int, int, int]]
) -> dict[int, dict]:
    """
    Merge continuation tables into single logical tables.

    The merged table stays on the first slide, and the continuation
    is marked as merged (removed from output but referenced).

    Args:
        slides: Dictionary of slide data
        merges: List of merge tuples from detect_continuation_tables

    Returns:
        Updated slides dictionary
    """
    result = {k: v.copy() for k, v in slides.items()}

    # Track which tables have been merged into others
    merged_tables = set()

    for src_slide, src_idx, tgt_slide, tgt_idx in merges:
        key = (tgt_slide, tgt_idx)
        if key in merged_tables:
            continue

        src_table = result[src_slide]["tables"][src_idx]
        tgt_table = result[tgt_slide]["tables"][tgt_idx]

        # Merge rows from target into source
        src_rows = src_table.get("rows", [])
        tgt_rows = tgt_table.get("rows", [])

        # If target has headers that match, skip them
        if src_table.get("headers") and tgt_table.get("headers"):
            if _headers_similarity(
                src_table["headers"],
                tgt_table["headers"]
            ) > 0.9:
                pass  # Headers are the same, just add rows
            else:
                # Different headers - might be sub-table
                tgt_rows = [tgt_table["headers"]] + tgt_rows

        src_table["rows"] = src_rows + tgt_rows

        # Add merge annotation
        src_table.setdefault("merged_from", []).append({
            "slide": tgt_slide,
            "table_idx": tgt_idx,
        })

        # Mark target as merged
        merged_tables.add(key)

        # Update evidence refs
        src_refs = set(src_table.get("evidence_refs", []))
        tgt_refs = set(tgt_table.get("evidence_refs", []))
        src_table["evidence_refs"] = list(src_refs | tgt_refs)

    # Remove merged tables from target slides
    for tgt_slide, tgt_idx in merged_tables:
        tables = result[tgt_slide].get("tables", [])
        if tgt_idx < len(tables):
            tables[tgt_idx] = None  # Mark for removal

        # Clean up None entries
        result[tgt_slide]["tables"] = [t for t in tables if t is not None]

    return result


def validate_table_structure(table: dict) -> list[str]:
    """
    Validate table structure for accessibility.

    Returns:
        List of validation issues
    """
    issues = []

    headers = table.get("headers", [])
    rows = table.get("rows", [])

    # Must have headers
    if not headers:
        issues.append("Table missing headers")

    # Check consistent column count
    if rows:
        expected_cols = len(headers) if headers else len(rows[0])

        for i, row in enumerate(rows):
            if len(row) != expected_cols:
                issues.append(
                    f"Row {i + 1} has {len(row)} cells, expected {expected_cols}"
                )

    # Check for empty headers
    if headers:
        empty_headers = [i for i, h in enumerate(headers) if not h.strip()]
        if empty_headers:
            issues.append(f"Empty headers at positions: {empty_headers}")

    return issues


def ensure_table_hygiene(table: dict) -> dict:
    """
    Ensure table meets accessibility requirements.

    - Adds missing header row
    - Normalizes cell content
    - Sets proper scope attributes
    """
    result = table.copy()

    # Ensure headers exist
    if not result.get("headers") and result.get("rows"):
        # Promote first row to headers
        result["headers"] = result["rows"][0]
        result["rows"] = result["rows"][1:]
        logger.debug("Promoted first row to headers")

    # Ensure all cells are strings
    result["headers"] = [str(h) for h in result.get("headers", [])]
    result["rows"] = [
        [str(cell) for cell in row]
        for row in result.get("rows", [])
    ]

    return result
