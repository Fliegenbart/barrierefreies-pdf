"""
Accessibility scoring for quality metrics.
"""

from typing import Any
from dataclasses import dataclass

from .checks import QAIssue


@dataclass
class AccessibilityScore:
    """Accessibility score breakdown."""
    overall: float  # 0-100
    structure: float
    images: float
    tables: float
    text: float
    navigation: float
    issues_count: int
    errors_count: int
    warnings_count: int

    def to_dict(self) -> dict:
        return {
            "overall": round(self.overall, 1),
            "breakdown": {
                "structure": round(self.structure, 1),
                "images": round(self.images, 1),
                "tables": round(self.tables, 1),
                "text": round(self.text, 1),
                "navigation": round(self.navigation, 1),
            },
            "issues": {
                "total": self.issues_count,
                "errors": self.errors_count,
                "warnings": self.warnings_count,
            },
        }


def calculate_score(
    issues: list[QAIssue],
    slides: dict[int, dict],
    verapdf_passed: bool
) -> AccessibilityScore:
    """
    Calculate accessibility score based on issues and content.

    Args:
        issues: List of QA issues
        slides: Dictionary of slide data
        verapdf_passed: Whether veraPDF validation passed

    Returns:
        AccessibilityScore with breakdown
    """
    # Count issues by category
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]

    # Count content elements
    total_images = 0
    total_tables = 0
    total_headings = 0

    for slide_data in slides.values():
        total_images += len(slide_data.get("figures", []))
        total_tables += len(slide_data.get("tables", []))
        for block in slide_data.get("content_blocks", []):
            if block.get("type") == "heading":
                total_headings += 1

    # Calculate sub-scores

    # Structure score (titles, headings, reading order)
    structure_issues = [
        i for i in issues
        if i.code in (
            "MISSING_TITLE", "EMPTY_TITLE", "INVALID_HEADING_LEVEL",
            "INCOMPLETE_READING_ORDER"
        )
    ]
    structure_score = _calculate_subscore(
        len(structure_issues),
        max(len(slides), 1),
        base_penalty=15
    )

    # Image score (alt text, decoratives)
    image_issues = [
        i for i in issues
        if i.code in (
            "MISSING_ALT_TEXT", "PLACEHOLDER_ALT_TEXT",
            "MISSING_LONGDESC", "DECORATIVE_HAS_ALT"
        )
    ]
    image_score = _calculate_subscore(
        len(image_issues),
        max(total_images, 1),
        base_penalty=20
    )

    # Table score
    table_issues = [
        i for i in issues
        if i.code in (
            "TABLE_NO_HEADERS", "TABLE_NO_CAPTION", "TABLE_INCONSISTENT_COLS"
        )
    ]
    table_score = _calculate_subscore(
        len(table_issues),
        max(total_tables, 1),
        base_penalty=15
    )

    # Text score (content quality)
    text_issues = [
        i for i in issues
        if i.code in (
            "EMPTY_CONTENT", "EMPTY_LIST", "CHART_CLAIM_MISMATCH"
        )
    ]
    text_score = _calculate_subscore(
        len(text_issues),
        max(len(slides) * 3, 1),  # Assume ~3 content blocks per slide
        base_penalty=10
    )

    # Navigation score (reading order, evidence)
    nav_issues = [
        i for i in issues
        if i.code in (
            "INCOMPLETE_READING_ORDER", "TITLE_NO_EVIDENCE"
        )
    ]
    navigation_score = _calculate_subscore(
        len(nav_issues),
        max(len(slides), 1),
        base_penalty=10
    )

    # Calculate overall score
    weights = {
        "structure": 0.25,
        "images": 0.25,
        "tables": 0.15,
        "text": 0.20,
        "navigation": 0.15,
    }

    overall = (
        structure_score * weights["structure"] +
        image_score * weights["images"] +
        table_score * weights["tables"] +
        text_score * weights["text"] +
        navigation_score * weights["navigation"]
    )

    # Apply veraPDF penalty
    if not verapdf_passed:
        overall = min(overall, 70)  # Cap at 70 if validation fails

    return AccessibilityScore(
        overall=overall,
        structure=structure_score,
        images=image_score,
        tables=table_score,
        text=text_score,
        navigation=navigation_score,
        issues_count=len(issues),
        errors_count=len(errors),
        warnings_count=len(warnings),
    )


def _calculate_subscore(
    issue_count: int,
    element_count: int,
    base_penalty: float
) -> float:
    """Calculate a sub-score based on issue ratio."""
    if element_count == 0:
        return 100.0

    # Each issue reduces score
    penalty = (issue_count / element_count) * base_penalty * 10
    score = max(0, 100 - penalty)

    return score


def generate_score_report(score: AccessibilityScore) -> str:
    """Generate a human-readable score report."""
    lines = [
        "# Accessibility Score Report",
        "",
        f"## Overall Score: {score.overall:.1f}/100",
        "",
        "### Category Breakdown",
        f"- Structure: {score.structure:.1f}/100",
        f"- Images: {score.images:.1f}/100",
        f"- Tables: {score.tables:.1f}/100",
        f"- Text: {score.text:.1f}/100",
        f"- Navigation: {score.navigation:.1f}/100",
        "",
        "### Issues Summary",
        f"- Total issues: {score.issues_count}",
        f"- Errors: {score.errors_count}",
        f"- Warnings: {score.warnings_count}",
    ]

    # Add rating
    if score.overall >= 90:
        rating = "Excellent"
    elif score.overall >= 75:
        rating = "Good"
    elif score.overall >= 60:
        rating = "Acceptable"
    elif score.overall >= 40:
        rating = "Needs Improvement"
    else:
        rating = "Poor"

    lines.extend([
        "",
        f"### Rating: {rating}",
    ])

    return "\n".join(lines)
