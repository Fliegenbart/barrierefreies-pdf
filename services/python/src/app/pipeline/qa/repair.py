"""
Targeted repairs for accessibility issues.
Fixes HTML and/or re-prompts VLM for corrections.
"""

import asyncio
import re
from pathlib import Path
from typing import Any, Optional

from ...safe_logging import get_logger
from .verapdf_map import MappedError, group_errors_by_repair, prioritize_repairs


logger = get_logger("qa.repair")


async def repair_from_errors(
    errors: list[dict],
    slides: dict[int, Any],
    html_path: Optional[Path] = None
) -> dict[str, Any]:
    """
    Repair issues based on veraPDF errors.

    Args:
        errors: List of veraPDF errors
        slides: Dictionary of slide states with VLM results
        html_path: Path to HTML file to modify

    Returns:
        Dictionary with repair results and statistics
    """
    from .verapdf_map import map_verapdf_errors

    # Map errors to HTML elements
    html_structure = _build_html_structure(html_path) if html_path else {}
    mapped_errors = map_verapdf_errors(errors, html_structure)

    # Group and prioritize repairs
    grouped = group_errors_by_repair(mapped_errors)
    prioritized = prioritize_repairs(grouped)

    repairs_made = 0
    repairs_failed = 0

    for action, action_errors in prioritized:
        logger.info(f"Attempting repair action '{action}' for {len(action_errors)} errors")

        try:
            if action == "set_document_title":
                await _repair_document_title(html_path, slides)
                repairs_made += 1

            elif action == "set_document_language":
                await _repair_document_language(html_path, slides)
                repairs_made += 1

            elif action == "add_alt_text":
                count = await _repair_alt_text(action_errors, slides, html_path)
                repairs_made += count

            elif action == "add_table_headers":
                count = await _repair_table_headers(action_errors, slides, html_path)
                repairs_made += count

            elif action == "add_th_scope":
                count = await _repair_th_scope(action_errors, html_path)
                repairs_made += count

            elif action == "fix_heading_hierarchy":
                count = await _repair_heading_hierarchy(action_errors, slides, html_path)
                repairs_made += count

            elif action == "mark_decorative":
                count = await _repair_decorative(action_errors, slides, html_path)
                repairs_made += count

            else:
                logger.warning(f"Unknown repair action: {action}")
                repairs_failed += len(action_errors)

        except Exception as e:
            logger.error(f"Repair action '{action}' failed: {e}")
            repairs_failed += len(action_errors)

    return {
        "repairs_made": repairs_made,
        "repairs_failed": repairs_failed,
        "total_errors": len(mapped_errors),
    }


def _build_html_structure(html_path: Path) -> dict:
    """Build a mapping of HTML element IDs to their info."""
    if not html_path or not html_path.exists():
        return {}

    structure = {}

    try:
        from bs4 import BeautifulSoup

        with open(html_path, 'r', encoding='utf-8') as f:
            soup = BeautifulSoup(f.read(), 'html.parser')

        struct_index = 0
        for elem in soup.find_all(id=True):
            elem_id = elem.get('id')
            structure[elem_id] = {
                "tag": elem.name,
                "struct_index": struct_index,
                "text": elem.get_text()[:50] if elem.string else "",
            }
            struct_index += 1

    except Exception as e:
        logger.warning(f"Failed to parse HTML structure: {e}")

    return structure


async def _repair_document_title(
    html_path: Optional[Path],
    slides: dict
) -> None:
    """Set document title from first slide."""
    if not html_path or not html_path.exists():
        return

    # Get title from first slide
    title = "Presentation"
    for slide_num in sorted(slides.keys()):
        slide_data = slides[slide_num]
        if hasattr(slide_data, 'vlm_result'):
            vlm_result = slide_data.vlm_result
        else:
            vlm_result = slide_data

        if vlm_result:
            title_data = vlm_result.get("title", {})
            if isinstance(title_data, dict):
                title = title_data.get("text", title)
            elif isinstance(title_data, str):
                title = title_data
            break

    # Update HTML
    content = html_path.read_text(encoding='utf-8')

    if '<title>' in content:
        content = re.sub(
            r'<title>.*?</title>',
            f'<title>{title}</title>',
            content,
            flags=re.DOTALL
        )
    else:
        content = content.replace(
            '<head>',
            f'<head>\n<title>{title}</title>'
        )

    html_path.write_text(content, encoding='utf-8')
    logger.info(f"Set document title: {title[:50]}")


async def _repair_document_language(
    html_path: Optional[Path],
    slides: dict
) -> None:
    """Set document language."""
    if not html_path or not html_path.exists():
        return

    # Determine language from slides
    lang = "de"
    for slide_data in slides.values():
        if hasattr(slide_data, 'vlm_result'):
            vlm_result = slide_data.vlm_result
        else:
            vlm_result = slide_data

        if vlm_result:
            lang = vlm_result.get("language", lang)
            break

    # Update HTML
    content = html_path.read_text(encoding='utf-8')
    content = re.sub(
        r'<html([^>]*)>',
        f'<html lang="{lang}"\\1>',
        content
    )
    html_path.write_text(content, encoding='utf-8')
    logger.info(f"Set document language: {lang}")


async def _repair_alt_text(
    errors: list[MappedError],
    slides: dict,
    html_path: Optional[Path]
) -> int:
    """Add missing alt text to images."""
    if not html_path or not html_path.exists():
        return 0

    repaired = 0
    content = html_path.read_text(encoding='utf-8')

    for error in errors:
        html_id = error.html_id
        if not html_id:
            continue

        # Find figure in slides
        slide_num = error.slide_num
        if slide_num and slide_num in slides:
            slide_data = slides[slide_num]
            if hasattr(slide_data, 'vlm_result'):
                vlm_result = slide_data.vlm_result
            else:
                vlm_result = slide_data

            figures = vlm_result.get("figures", []) if vlm_result else []

            # Extract figure index from ID
            match = re.search(r'fig(\d+)', html_id)
            if match:
                fig_idx = int(match.group(1))
                if fig_idx < len(figures):
                    alt_text = figures[fig_idx].get("alt_text", "Image")
                    if not alt_text:
                        alt_text = "Image"

                    # Update HTML
                    pattern = f'id="{html_id}"[^>]*alt=""'
                    replacement = f'id="{html_id}" alt="{alt_text}"'
                    if pattern in content:
                        content = content.replace(pattern, replacement)
                        repaired += 1

    html_path.write_text(content, encoding='utf-8')
    logger.info(f"Repaired {repaired} alt text issues")
    return repaired


async def _repair_table_headers(
    errors: list[MappedError],
    slides: dict,
    html_path: Optional[Path]
) -> int:
    """Add missing table headers."""
    if not html_path or not html_path.exists():
        return 0

    try:
        from bs4 import BeautifulSoup

        content = html_path.read_text(encoding='utf-8')
        soup = BeautifulSoup(content, 'html.parser')
        repaired = 0

        for error in errors:
            html_id = error.html_id
            if not html_id:
                continue

            table = soup.find(id=html_id)
            if table and table.name == 'table':
                # Check if thead exists
                if not table.find('thead'):
                    first_row = table.find('tr')
                    if first_row:
                        # Convert first row to thead
                        thead = soup.new_tag('thead')
                        for td in first_row.find_all('td'):
                            th = soup.new_tag('th', scope='col')
                            th.string = td.get_text()
                            td.replace_with(th)
                        first_row.wrap(thead)
                        repaired += 1

        html_path.write_text(str(soup), encoding='utf-8')
        logger.info(f"Repaired {repaired} table header issues")
        return repaired

    except ImportError:
        logger.warning("BeautifulSoup not available for table repair")
        return 0


async def _repair_th_scope(
    errors: list[MappedError],
    html_path: Optional[Path]
) -> int:
    """Add scope attribute to table headers."""
    if not html_path or not html_path.exists():
        return 0

    try:
        from bs4 import BeautifulSoup

        content = html_path.read_text(encoding='utf-8')
        soup = BeautifulSoup(content, 'html.parser')
        repaired = 0

        for th in soup.find_all('th'):
            if not th.get('scope'):
                # Determine scope based on position
                parent = th.parent
                if parent and parent.name == 'tr':
                    if parent.parent and parent.parent.name == 'thead':
                        th['scope'] = 'col'
                    else:
                        # First cell in row might be row header
                        if parent.find('th') == th:
                            th['scope'] = 'row'
                        else:
                            th['scope'] = 'col'
                    repaired += 1

        html_path.write_text(str(soup), encoding='utf-8')
        logger.info(f"Repaired {repaired} th scope issues")
        return repaired

    except ImportError:
        logger.warning("BeautifulSoup not available for scope repair")
        return 0


async def _repair_heading_hierarchy(
    errors: list[MappedError],
    slides: dict,
    html_path: Optional[Path]
) -> int:
    """Fix heading hierarchy issues."""
    if not html_path or not html_path.exists():
        return 0

    content = html_path.read_text(encoding='utf-8')
    repaired = 0

    # Find heading level jumps (e.g., h2 -> h4)
    headings = re.findall(r'<h(\d)[^>]*>', content)
    current_level = 1

    for i, level_str in enumerate(headings):
        level = int(level_str)
        if level > current_level + 1:
            # Need to fix this heading
            # Find and replace in content
            pattern = f'<h{level}([^>]*)>'
            expected_level = current_level + 1
            replacement = f'<h{expected_level}\\1>'
            content = re.sub(pattern, replacement, content, count=1)
            repaired += 1
            current_level = expected_level
        else:
            current_level = level

    html_path.write_text(content, encoding='utf-8')
    logger.info(f"Repaired {repaired} heading hierarchy issues")
    return repaired


async def _repair_decorative(
    errors: list[MappedError],
    slides: dict,
    html_path: Optional[Path]
) -> int:
    """Mark images as decorative artifacts."""
    if not html_path or not html_path.exists():
        return 0

    content = html_path.read_text(encoding='utf-8')
    repaired = 0

    for error in errors:
        html_id = error.html_id
        if not html_id:
            continue

        # Add role="presentation" and empty alt
        pattern = f'id="{html_id}"'
        if pattern in content:
            replacement = f'id="{html_id}" role="presentation" alt=""'
            content = content.replace(pattern, replacement)
            repaired += 1

    html_path.write_text(content, encoding='utf-8')
    logger.info(f"Marked {repaired} images as decorative")
    return repaired
