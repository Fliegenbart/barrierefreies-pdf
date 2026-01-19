"""
Report generation for validation and processing results.
"""

import json
from pathlib import Path
from datetime import datetime
from typing import Any

from ...safe_logging import get_logger


logger = get_logger("report")


def generate_json_report(
    job_id: str,
    slides: dict[int, dict],
    verapdf_result: dict,
    qa_issues: list[dict],
    score: dict,
    processing_time: float
) -> dict:
    """Generate JSON report of processing results."""
    return {
        "report_version": "1.0",
        "generated_at": datetime.utcnow().isoformat(),
        "job_id": job_id,
        "summary": {
            "total_slides": len(slides),
            "pdfua_compliant": verapdf_result.get("passed", False),
            "accessibility_score": score.get("overall", 0),
            "processing_time_seconds": processing_time,
        },
        "validation": {
            "profile": verapdf_result.get("profile", "ua1"),
            "passed": verapdf_result.get("passed", False),
            "error_count": verapdf_result.get("error_count", 0),
            "warning_count": verapdf_result.get("warning_count", 0),
            "errors": verapdf_result.get("errors", [])[:20],  # Limit
        },
        "quality": {
            "score": score,
            "issues_count": len(qa_issues),
            "issues": qa_issues[:50],  # Limit
        },
        "slides": [
            {
                "slide_num": num,
                "title": _get_title(data),
                "content_blocks": len(data.get("content_blocks", [])),
                "figures": len(data.get("figures", [])),
                "tables": len(data.get("tables", [])),
                "warnings": data.get("warnings", []),
            }
            for num, data in sorted(slides.items())
        ],
    }


def generate_html_report(report_data: dict) -> str:
    """Generate HTML report from JSON report data."""
    summary = report_data.get("summary", {})
    validation = report_data.get("validation", {})
    quality = report_data.get("quality", {})
    slides = report_data.get("slides", [])

    passed = validation.get("passed", False)
    status_class = "success" if passed else "failure"
    status_text = "PASSED" if passed else "FAILED"

    html = f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Accessibility Report - {report_data.get("job_id", "")[:8]}</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 900px; margin: 0 auto; padding: 2rem; }}
h1 {{ color: #333; }}
.summary {{ background: #f5f5f5; padding: 1.5rem; border-radius: 8px; margin: 1rem 0; }}
.success {{ color: #28a745; }}
.failure {{ color: #dc3545; }}
.score {{ font-size: 2rem; font-weight: bold; }}
.section {{ margin: 2rem 0; }}
table {{ width: 100%; border-collapse: collapse; margin: 1rem 0; }}
th, td {{ padding: 0.75rem; text-align: left; border-bottom: 1px solid #ddd; }}
th {{ background: #f5f5f5; }}
.error {{ background: #fff3cd; }}
.warning {{ background: #fff8e1; }}
details {{ margin: 0.5rem 0; }}
summary {{ cursor: pointer; padding: 0.5rem; background: #eee; }}
</style>
</head>
<body>
<h1>PDF/UA Accessibility Report</h1>

<div class="summary">
    <p><strong>Job ID:</strong> {report_data.get("job_id", "N/A")}</p>
    <p><strong>Generated:</strong> {report_data.get("generated_at", "N/A")}</p>
    <p><strong>Processing Time:</strong> {summary.get("processing_time_seconds", 0):.1f}s</p>
    <p><strong>Slides:</strong> {summary.get("total_slides", 0)}</p>
</div>

<div class="section">
    <h2>Validation Status: <span class="{status_class}">{status_text}</span></h2>
    <p>Profile: {validation.get("profile", "N/A")}</p>
    <p>Errors: {validation.get("error_count", 0)} | Warnings: {validation.get("warning_count", 0)}</p>
</div>

<div class="section">
    <h2>Accessibility Score</h2>
    <p class="score {status_class}">{quality.get("score", {}).get("overall", 0):.0f}/100</p>
    <table>
        <tr><th>Category</th><th>Score</th></tr>
'''

    breakdown = quality.get("score", {}).get("breakdown", {})
    for category, cat_score in breakdown.items():
        html += f'        <tr><td>{category.title()}</td><td>{cat_score:.0f}</td></tr>\n'

    html += '''    </table>
</div>

<div class="section">
    <h2>Validation Errors</h2>
'''

    errors = validation.get("errors", [])
    if errors:
        html += '    <table>\n        <tr><th>Rule</th><th>Message</th></tr>\n'
        for error in errors[:20]:
            html += f'        <tr class="error"><td>{error.get("rule_id", "")}</td><td>{error.get("message", "")}</td></tr>\n'
        html += '    </table>\n'
    else:
        html += '    <p>No validation errors found.</p>\n'

    html += '''</div>

<div class="section">
    <h2>Slides Summary</h2>
    <table>
        <tr><th>Slide</th><th>Title</th><th>Blocks</th><th>Figures</th><th>Tables</th></tr>
'''

    for slide in slides:
        title = slide.get("title", "")[:40]
        html += f'''        <tr>
            <td>{slide.get("slide_num", 0)}</td>
            <td>{title}</td>
            <td>{slide.get("content_blocks", 0)}</td>
            <td>{slide.get("figures", 0)}</td>
            <td>{slide.get("tables", 0)}</td>
        </tr>
'''

    html += '''    </table>
</div>

<div class="section">
    <h2>Quality Issues</h2>
'''

    issues = quality.get("issues", [])
    if issues:
        for issue in issues[:30]:
            severity = issue.get("severity", "info")
            html += f'''    <details>
        <summary class="{severity}">[{severity.upper()}] {issue.get("code", "")}: Slide {issue.get("slide_num", "?")}</summary>
        <p>{issue.get("message", "")}</p>
    </details>
'''
    else:
        html += '    <p>No quality issues found.</p>\n'

    html += '''</div>

</body>
</html>'''

    return html


def _get_title(slide_data: dict) -> str:
    """Extract title from slide data."""
    title = slide_data.get("title")
    if isinstance(title, dict):
        return title.get("text", "")[:50]
    elif isinstance(title, str):
        return title[:50]
    return ""


async def save_reports(
    output_dir: Path,
    job_id: str,
    slides: dict[int, dict],
    verapdf_result: dict,
    qa_issues: list[dict],
    score: dict,
    processing_time: float
) -> tuple[Path, Path]:
    """
    Generate and save JSON and HTML reports.

    Returns:
        Tuple of (json_path, html_path)
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate JSON report
    json_data = generate_json_report(
        job_id, slides, verapdf_result, qa_issues, score, processing_time
    )

    json_path = output_dir / "report.json"
    json_path.write_text(json.dumps(json_data, indent=2, ensure_ascii=False))

    # Generate HTML report
    html_content = generate_html_report(json_data)
    html_path = output_dir / "report.html"
    html_path.write_text(html_content, encoding='utf-8')

    logger.info(f"Reports saved: {json_path}, {html_path}")

    return json_path, html_path
