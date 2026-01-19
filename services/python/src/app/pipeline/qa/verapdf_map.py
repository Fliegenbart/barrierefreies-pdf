"""
Map veraPDF errors back to HTML element IDs for targeted repairs.
"""

import re
from typing import Optional
from dataclasses import dataclass

from ...safe_logging import get_logger


logger = get_logger("qa.verapdf_map")


@dataclass
class MappedError:
    """A veraPDF error mapped to an HTML element."""
    rule_id: str
    message: str
    severity: str
    html_id: Optional[str] = None
    slide_num: Optional[int] = None
    element_type: Optional[str] = None
    repair_action: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "message": self.message,
            "severity": self.severity,
            "html_id": self.html_id,
            "slide_num": self.slide_num,
            "element_type": self.element_type,
            "repair_action": self.repair_action,
        }


# Mapping of veraPDF rule IDs to repair actions
REPAIR_ACTIONS = {
    # Document structure
    "PDFA_1-1": {
        "action": "set_document_title",
        "description": "Add document title",
    },
    "PDFUA_1-1": {
        "action": "set_document_language",
        "description": "Set document language",
    },

    # Images
    "PDFUA_7-1": {
        "action": "add_alt_text",
        "description": "Add alternative text to image",
    },
    "PDFUA_7-3": {
        "action": "mark_decorative",
        "description": "Mark image as artifact/decorative",
    },

    # Tables
    "PDFUA_5-1": {
        "action": "add_table_headers",
        "description": "Add table header cells",
    },
    "PDFUA_5-2": {
        "action": "add_th_scope",
        "description": "Add scope attribute to table headers",
    },
    "PDFUA_5-3": {
        "action": "fix_table_structure",
        "description": "Fix table structure",
    },

    # Headings
    "PDFUA_4-1": {
        "action": "fix_heading_hierarchy",
        "description": "Fix heading hierarchy",
    },

    # Links
    "PDFUA_8-1": {
        "action": "add_link_text",
        "description": "Add descriptive link text",
    },

    # Lists
    "PDFUA_6-1": {
        "action": "fix_list_structure",
        "description": "Fix list structure",
    },

    # Fonts
    "PDFA_2-1": {
        "action": "embed_font",
        "description": "Embed font",
    },
}


def map_verapdf_errors(
    verapdf_errors: list[dict],
    html_structure: dict
) -> list[MappedError]:
    """
    Map veraPDF errors to HTML elements.

    Args:
        verapdf_errors: List of errors from veraPDF
        html_structure: Dictionary mapping element IDs to their info

    Returns:
        List of mapped errors with repair actions
    """
    mapped = []

    for error in verapdf_errors:
        rule_id = error.get("ruleId", error.get("rule_id", ""))
        message = error.get("message", "")
        severity = error.get("severity", "error")

        # Extract context from error
        context = error.get("context", "")
        location = error.get("location", "")

        # Try to identify HTML element
        html_id = _extract_html_id(context, location, html_structure)
        slide_num = _extract_slide_num(context, location, html_id)
        element_type = _determine_element_type(rule_id, context)

        # Get repair action
        repair_info = REPAIR_ACTIONS.get(rule_id, {})
        repair_action = repair_info.get("action")

        mapped.append(MappedError(
            rule_id=rule_id,
            message=message,
            severity=severity,
            html_id=html_id,
            slide_num=slide_num,
            element_type=element_type,
            repair_action=repair_action,
        ))

    logger.info(
        f"Mapped {len(mapped)} veraPDF errors, "
        f"{sum(1 for m in mapped if m.html_id)} with HTML IDs"
    )

    return mapped


def _extract_html_id(
    context: str,
    location: str,
    html_structure: dict
) -> Optional[str]:
    """Try to extract HTML element ID from error context."""
    # Look for our element ID pattern
    patterns = [
        r's(\d+)_b(\d+)',  # Block: s1_b0
        r's(\d+)_fig(\d+)',  # Figure: s1_fig0
        r's(\d+)_tbl(\d+)',  # Table: s1_tbl0
        r's(\d+)_h(\d+)',  # Heading: s1_h1
    ]

    combined = context + " " + location

    for pattern in patterns:
        match = re.search(pattern, combined)
        if match:
            return match.group(0)

    # Try to match by structure order
    # veraPDF often gives structure element index
    struct_match = re.search(r'StructElem\[(\d+)\]', combined)
    if struct_match:
        idx = int(struct_match.group(1))
        # Look up in html_structure by index
        for html_id, info in html_structure.items():
            if info.get("struct_index") == idx:
                return html_id

    return None


def _extract_slide_num(
    context: str,
    location: str,
    html_id: Optional[str]
) -> Optional[int]:
    """Extract slide number from context or HTML ID."""
    if html_id:
        match = re.match(r's(\d+)', html_id)
        if match:
            return int(match.group(1))

    # Try to find page/slide reference
    combined = context + " " + location
    page_match = re.search(r'page[:\s]*(\d+)', combined, re.IGNORECASE)
    if page_match:
        return int(page_match.group(1))

    return None


def _determine_element_type(rule_id: str, context: str) -> Optional[str]:
    """Determine element type from rule ID or context."""
    # From rule ID
    if "PDFUA_7" in rule_id:
        return "image"
    if "PDFUA_5" in rule_id:
        return "table"
    if "PDFUA_4" in rule_id:
        return "heading"
    if "PDFUA_6" in rule_id:
        return "list"
    if "PDFUA_8" in rule_id:
        return "link"

    # From context
    context_lower = context.lower()
    if "figure" in context_lower or "image" in context_lower:
        return "image"
    if "table" in context_lower:
        return "table"
    if "heading" in context_lower or "<h" in context_lower:
        return "heading"
    if "list" in context_lower:
        return "list"

    return None


def group_errors_by_repair(
    mapped_errors: list[MappedError]
) -> dict[str, list[MappedError]]:
    """Group errors by repair action for batch processing."""
    groups: dict[str, list[MappedError]] = {}

    for error in mapped_errors:
        action = error.repair_action or "unknown"
        if action not in groups:
            groups[action] = []
        groups[action].append(error)

    return groups


def prioritize_repairs(
    grouped_errors: dict[str, list[MappedError]]
) -> list[tuple[str, list[MappedError]]]:
    """Prioritize repairs by impact and effort."""
    priority_order = [
        "set_document_title",
        "set_document_language",
        "add_alt_text",
        "add_table_headers",
        "add_th_scope",
        "fix_heading_hierarchy",
        "mark_decorative",
        "fix_table_structure",
        "fix_list_structure",
        "add_link_text",
        "embed_font",
        "unknown",
    ]

    result = []

    for action in priority_order:
        if action in grouped_errors:
            result.append((action, grouped_errors[action]))

    # Add any remaining actions not in priority list
    for action, errors in grouped_errors.items():
        if action not in priority_order:
            result.append((action, errors))

    return result
