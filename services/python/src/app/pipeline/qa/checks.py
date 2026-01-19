"""
Quality assurance checks for accessibility compliance.
Includes chart hallucination detection and content validation.
"""

import re
from typing import Any
from dataclasses import dataclass, field

from ...safe_logging import get_logger


logger = get_logger("qa.checks")


@dataclass
class QAIssue:
    """A quality assurance issue."""
    code: str
    severity: str  # "error", "warning", "info"
    message: str
    slide_num: int
    element_id: str = ""
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "slide_num": self.slide_num,
            "element_id": self.element_id,
            "details": self.details,
        }


class QAChecker:
    """Runs quality assurance checks on slide content."""

    def __init__(self):
        self.logger = get_logger("qa.checker")

    def check_slide(
        self,
        slide_data: dict,
        evidence_pack: dict
    ) -> list[QAIssue]:
        """Run all checks on a slide."""
        issues = []

        slide_num = slide_data.get("slide_num", 0)

        # Check title
        issues.extend(self._check_title(slide_data, slide_num))

        # Check content blocks
        issues.extend(self._check_content_blocks(slide_data, slide_num))

        # Check figures
        issues.extend(self._check_figures(slide_data, evidence_pack, slide_num))

        # Check tables
        issues.extend(self._check_tables(slide_data, slide_num))

        # Check chart descriptions for hallucinations
        issues.extend(self._check_chart_hallucinations(
            slide_data, evidence_pack, slide_num
        ))

        # Check reading order coverage
        issues.extend(self._check_reading_order(slide_data, slide_num))

        return issues

    def _check_title(self, slide_data: dict, slide_num: int) -> list[QAIssue]:
        """Check title presence and content."""
        issues = []
        title = slide_data.get("title")

        if not title:
            issues.append(QAIssue(
                code="MISSING_TITLE",
                severity="warning",
                message="Slide has no title",
                slide_num=slide_num,
            ))
        elif isinstance(title, dict):
            text = title.get("text", "")
            if not text.strip():
                issues.append(QAIssue(
                    code="EMPTY_TITLE",
                    severity="warning",
                    message="Slide title is empty",
                    slide_num=slide_num,
                ))
            elif not title.get("evidence_refs"):
                issues.append(QAIssue(
                    code="TITLE_NO_EVIDENCE",
                    severity="info",
                    message="Title has no evidence references",
                    slide_num=slide_num,
                ))

        return issues

    def _check_content_blocks(
        self,
        slide_data: dict,
        slide_num: int
    ) -> list[QAIssue]:
        """Check content blocks for issues."""
        issues = []

        for i, block in enumerate(slide_data.get("content_blocks", [])):
            block_id = f"block_{i}"

            # Check for empty content
            if block.get("type") in ("paragraph", "quote"):
                if not block.get("text", "").strip():
                    issues.append(QAIssue(
                        code="EMPTY_CONTENT",
                        severity="warning",
                        message=f"Content block {block_id} is empty",
                        slide_num=slide_num,
                        element_id=block_id,
                    ))

            # Check lists have items
            if block.get("type") == "list":
                if not block.get("items"):
                    issues.append(QAIssue(
                        code="EMPTY_LIST",
                        severity="warning",
                        message=f"List {block_id} has no items",
                        slide_num=slide_num,
                        element_id=block_id,
                    ))

            # Check heading levels
            if block.get("type") == "heading":
                level = block.get("level", 2)
                if level < 1 or level > 6:
                    issues.append(QAIssue(
                        code="INVALID_HEADING_LEVEL",
                        severity="error",
                        message=f"Invalid heading level {level}",
                        slide_num=slide_num,
                        element_id=block_id,
                    ))

        return issues

    def _check_figures(
        self,
        slide_data: dict,
        evidence_pack: dict,
        slide_num: int
    ) -> list[QAIssue]:
        """Check figures for accessibility compliance."""
        issues = []

        for i, figure in enumerate(slide_data.get("figures", [])):
            fig_id = f"figure_{i}"
            is_decorative = figure.get("is_decorative", False)

            if not is_decorative:
                alt_text = figure.get("alt_text", "")

                # Check for missing alt text
                if not alt_text.strip():
                    issues.append(QAIssue(
                        code="MISSING_ALT_TEXT",
                        severity="error",
                        message=f"Figure {fig_id} missing alt text",
                        slide_num=slide_num,
                        element_id=fig_id,
                    ))

                # Check for placeholder alt text
                placeholder_patterns = [
                    r"^image$",
                    r"^picture$",
                    r"^figure$",
                    r"^bild$",
                    r"^grafik$",
                ]
                for pattern in placeholder_patterns:
                    if re.match(pattern, alt_text.lower().strip()):
                        issues.append(QAIssue(
                            code="PLACEHOLDER_ALT_TEXT",
                            severity="warning",
                            message=f"Figure {fig_id} has placeholder alt text",
                            slide_num=slide_num,
                            element_id=fig_id,
                        ))
                        break

                # Check complex figures have longdesc
                if figure.get("type") in ("chart", "diagram"):
                    if not figure.get("longdesc"):
                        issues.append(QAIssue(
                            code="MISSING_LONGDESC",
                            severity="warning",
                            message=f"Complex figure {fig_id} missing long description",
                            slide_num=slide_num,
                            element_id=fig_id,
                        ))

            else:
                # Decorative should have empty alt
                if figure.get("alt_text", "").strip():
                    issues.append(QAIssue(
                        code="DECORATIVE_HAS_ALT",
                        severity="warning",
                        message=f"Decorative figure {fig_id} should have empty alt",
                        slide_num=slide_num,
                        element_id=fig_id,
                    ))

        return issues

    def _check_tables(self, slide_data: dict, slide_num: int) -> list[QAIssue]:
        """Check tables for accessibility."""
        issues = []

        for i, table in enumerate(slide_data.get("tables", [])):
            table_id = f"table_{i}"

            # Check for headers
            if not table.get("headers"):
                issues.append(QAIssue(
                    code="TABLE_NO_HEADERS",
                    severity="error",
                    message=f"Table {table_id} has no headers",
                    slide_num=slide_num,
                    element_id=table_id,
                ))

            # Check for caption
            if not table.get("caption"):
                issues.append(QAIssue(
                    code="TABLE_NO_CAPTION",
                    severity="info",
                    message=f"Table {table_id} has no caption",
                    slide_num=slide_num,
                    element_id=table_id,
                ))

            # Check column consistency
            headers = table.get("headers", [])
            rows = table.get("rows", [])

            if headers and rows:
                expected_cols = len(headers)
                for row_idx, row in enumerate(rows):
                    if len(row) != expected_cols:
                        issues.append(QAIssue(
                            code="TABLE_INCONSISTENT_COLS",
                            severity="error",
                            message=f"Table {table_id} row {row_idx} has wrong column count",
                            slide_num=slide_num,
                            element_id=table_id,
                            details={"expected": expected_cols, "actual": len(row)},
                        ))

        return issues

    def _check_chart_hallucinations(
        self,
        slide_data: dict,
        evidence_pack: dict,
        slide_num: int
    ) -> list[QAIssue]:
        """Check chart descriptions for hallucinated data."""
        issues = []

        charts = evidence_pack.get("charts", [])
        figures = slide_data.get("figures", [])

        for i, figure in enumerate(figures):
            if figure.get("type") != "chart":
                continue

            fig_id = f"figure_{i}"
            longdesc = figure.get("longdesc", "")

            if not longdesc or not charts:
                continue

            # Find matching chart data
            chart_data = charts[0] if charts else {}  # Simplified matching

            # Extract numeric claims from description
            numeric_claims = re.findall(
                r'(\d+(?:\.\d+)?)\s*%|(\d+(?:\.\d+)?)\s*(?:€|EUR|USD|\$)',
                longdesc
            )

            metrics = chart_data.get("derived_metrics", {})
            chart_values = []
            for series in chart_data.get("series", []):
                chart_values.extend([v for v in series.get("values", []) if v is not None])

            # Check claims against chart data
            for claim in numeric_claims:
                value = float(claim[0] or claim[1])

                # Check if this value exists in chart data (with tolerance)
                found = False
                for chart_val in chart_values:
                    if abs(chart_val - value) < 0.5:  # Tolerance
                        found = True
                        break

                # Also check deltas
                for delta in metrics.get("deltas", []):
                    if abs(delta.get("delta_pct", 0) - value) < 1:
                        found = True
                        break

                if not found and chart_values:
                    issues.append(QAIssue(
                        code="CHART_CLAIM_MISMATCH",
                        severity="error",
                        message=f"Chart claim '{value}' not found in chart data",
                        slide_num=slide_num,
                        element_id=fig_id,
                        details={
                            "claimed_value": value,
                            "chart_values": chart_values[:10],
                        },
                    ))

        return issues

    def _check_reading_order(
        self,
        slide_data: dict,
        slide_num: int
    ) -> list[QAIssue]:
        """Check that all content is in reading order."""
        issues = []

        reading_order = set(slide_data.get("reading_order", []))

        # Collect all content IDs
        content_ids = set()

        if slide_data.get("title"):
            content_ids.add("title")

        for i in range(len(slide_data.get("content_blocks", []))):
            content_ids.add(f"block_{i}")

        for i in range(len(slide_data.get("figures", []))):
            content_ids.add(f"figure_{i}")

        for i in range(len(slide_data.get("tables", []))):
            content_ids.add(f"table_{i}")

        # Check for missing items
        missing = content_ids - reading_order

        if missing:
            issues.append(QAIssue(
                code="INCOMPLETE_READING_ORDER",
                severity="warning",
                message=f"Reading order missing {len(missing)} items",
                slide_num=slide_num,
                details={"missing": list(missing)},
            ))

        return issues


def run_qa_checks(
    slides: dict[int, dict],
    evidence_packs: dict[int, dict]
) -> list[QAIssue]:
    """Run QA checks on all slides."""
    checker = QAChecker()
    all_issues = []

    for slide_num, slide_data in slides.items():
        evidence_pack = evidence_packs.get(slide_num, {})
        issues = checker.check_slide(slide_data, evidence_pack)
        all_issues.extend(issues)

    logger.info(
        f"QA checks complete: {len(all_issues)} issues found "
        f"({sum(1 for i in all_issues if i.severity == 'error')} errors)"
    )

    return all_issues
