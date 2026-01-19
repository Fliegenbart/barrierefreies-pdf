"""
Semantic HTML rendering optimized for PDF/UA conversion.
Generates accessible HTML with stable element IDs for veraPDF error mapping.
"""

import asyncio
from pathlib import Path
from typing import Any, Optional
import html

from ...config import get_config
from ...safe_logging import get_logger


logger = get_logger("html_render")


class HTMLRenderer:
    """Renders semantic HTML from analyzed slide data."""

    def __init__(self, lang: str = "de", title: str = "Presentation"):
        self.lang = lang
        self.title = title
        self.config = get_config()

    def render_document(
        self,
        slides: dict[int, dict],
        pptx_data: dict
    ) -> str:
        """Render complete HTML document."""
        # Get title from first slide or pptx data
        doc_title = self.title
        for slide_num in sorted(slides.keys()):
            slide = slides[slide_num]
            if title := slide.get("title"):
                if isinstance(title, dict):
                    doc_title = title.get("text", doc_title)
                else:
                    doc_title = str(title)
                break

        # Detect language
        for slide in slides.values():
            if lang := slide.get("language"):
                self.lang = lang
                break

        # Build document
        parts = [
            self._render_doctype(),
            self._render_head(doc_title),
            '<body>',
            '<main role="main">',
        ]

        for slide_num in sorted(slides.keys()):
            slide_html = self._render_slide(slide_num, slides[slide_num])
            parts.append(slide_html)

        parts.extend([
            '</main>',
            '</body>',
            '</html>',
        ])

        return '\n'.join(parts)

    def _render_doctype(self) -> str:
        """Render HTML5 doctype."""
        return '<!DOCTYPE html>'

    def _render_head(self, title: str) -> str:
        """Render document head."""
        return f'''<html lang="{self.lang}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(title)}</title>
<style>
/* Accessibility-focused styles */
:root {{
  font-family: 'Noto Sans', Arial, sans-serif;
  line-height: 1.6;
}}
.sr-only {{
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  border: 0;
}}
.slide {{
  page-break-after: always;
  margin-bottom: 2rem;
  padding: 1rem;
}}
figure {{
  margin: 1rem 0;
}}
figcaption {{
  font-style: italic;
}}
table {{
  border-collapse: collapse;
  width: 100%;
  margin: 1rem 0;
}}
th, td {{
  border: 1px solid #333;
  padding: 0.5rem;
  text-align: left;
}}
th {{
  background-color: #f5f5f5;
}}
.longdesc {{
  background: #f9f9f9;
  padding: 0.5rem;
  border-left: 3px solid #666;
  margin-top: 0.5rem;
}}
</style>
</head>'''

    def _render_slide(self, slide_num: int, slide_data: dict) -> str:
        """Render a single slide as HTML section."""
        parts = [
            f'<section class="slide" id="s{slide_num}" aria-label="Slide {slide_num}">'
        ]

        # Render title as h1
        if title := slide_data.get("title"):
            title_text = title.get("text", "") if isinstance(title, dict) else str(title)
            if title_text.strip():
                parts.append(
                    f'<h1 id="s{slide_num}_title">{html.escape(title_text)}</h1>'
                )

        # Render content in reading order
        reading_order = slide_data.get("reading_order", [])

        if reading_order:
            for item_id in reading_order:
                if item_id == "title":
                    continue  # Already rendered

                if item_id.startswith("block_"):
                    idx = int(item_id.split("_")[1])
                    blocks = slide_data.get("content_blocks", [])
                    if idx < len(blocks):
                        parts.append(self._render_content_block(
                            slide_num, idx, blocks[idx]
                        ))

                elif item_id.startswith("figure_"):
                    idx = int(item_id.split("_")[1])
                    figures = slide_data.get("figures", [])
                    if idx < len(figures):
                        parts.append(self._render_figure(
                            slide_num, idx, figures[idx]
                        ))

                elif item_id.startswith("table_"):
                    idx = int(item_id.split("_")[1])
                    tables = slide_data.get("tables", [])
                    if idx < len(tables):
                        parts.append(self._render_table(
                            slide_num, idx, tables[idx]
                        ))
        else:
            # Fallback: render in order
            for i, block in enumerate(slide_data.get("content_blocks", [])):
                parts.append(self._render_content_block(slide_num, i, block))

            for i, figure in enumerate(slide_data.get("figures", [])):
                parts.append(self._render_figure(slide_num, i, figure))

            for i, table in enumerate(slide_data.get("tables", [])):
                parts.append(self._render_table(slide_num, i, table))

        parts.append('</section>')

        return '\n'.join(parts)

    def _render_content_block(
        self,
        slide_num: int,
        idx: int,
        block: dict
    ) -> str:
        """Render a content block (heading, paragraph, list)."""
        block_id = f"s{slide_num}_b{idx}"
        block_type = block.get("type", "paragraph")

        if block_type == "heading":
            level = block.get("level", 2)
            level = max(1, min(6, level))  # Clamp to valid range
            text = html.escape(block.get("text", ""))
            return f'<h{level} id="{block_id}">{text}</h{level}>'

        elif block_type == "paragraph":
            text = html.escape(block.get("text", ""))
            return f'<p id="{block_id}">{text}</p>'

        elif block_type == "list":
            items = block.get("items", [])
            list_items = '\n'.join(
                f'<li>{html.escape(item)}</li>'
                for item in items
            )
            return f'<ul id="{block_id}">\n{list_items}\n</ul>'

        elif block_type == "quote":
            text = html.escape(block.get("text", ""))
            return f'<blockquote id="{block_id}">{text}</blockquote>'

        elif block_type == "code":
            text = html.escape(block.get("text", ""))
            return f'<pre id="{block_id}"><code>{text}</code></pre>'

        else:
            text = html.escape(block.get("text", ""))
            return f'<div id="{block_id}">{text}</div>'

    def _render_figure(
        self,
        slide_num: int,
        idx: int,
        figure: dict
    ) -> str:
        """Render a figure (image, chart, diagram)."""
        fig_id = f"s{slide_num}_fig{idx}"
        fig_type = figure.get("type", "image")
        is_decorative = figure.get("is_decorative", False)

        if is_decorative:
            # Decorative images: use CSS background or presentational role
            return f'<div id="{fig_id}" role="presentation" aria-hidden="true"></div>'

        alt_text = html.escape(figure.get("alt_text", "Image"))
        longdesc = figure.get("longdesc", "")

        parts = [f'<figure id="{fig_id}">']

        # For now, placeholder for actual image
        # In production, this would reference the extracted image
        parts.append(
            f'<div role="img" aria-label="{alt_text}">'
            f'[{fig_type.upper()}: {alt_text}]'
            f'</div>'
        )

        # Caption with alt text
        parts.append(f'<figcaption>{alt_text}</figcaption>')

        # Long description for complex figures
        if longdesc:
            escaped_longdesc = html.escape(longdesc)
            parts.append(
                f'<details class="longdesc">'
                f'<summary>Detailed Description</summary>'
                f'<p>{escaped_longdesc}</p>'
                f'</details>'
            )

        parts.append('</figure>')

        return '\n'.join(parts)

    def _render_table(
        self,
        slide_num: int,
        idx: int,
        table: dict
    ) -> str:
        """Render a data table with proper accessibility structure."""
        table_id = f"s{slide_num}_tbl{idx}"
        caption = table.get("caption", "")
        headers = table.get("headers", [])
        rows = table.get("rows", [])

        parts = [f'<table id="{table_id}">']

        # Caption
        if caption:
            parts.append(f'<caption>{html.escape(caption)}</caption>')

        # Header row
        if headers:
            parts.append('<thead>')
            parts.append('<tr>')
            for header in headers:
                parts.append(f'<th scope="col">{html.escape(str(header))}</th>')
            parts.append('</tr>')
            parts.append('</thead>')

        # Body rows
        if rows:
            parts.append('<tbody>')
            for row in rows:
                parts.append('<tr>')
                for i, cell in enumerate(row):
                    # First column might be row header
                    if i == 0 and headers:
                        parts.append(f'<th scope="row">{html.escape(str(cell))}</th>')
                    else:
                        parts.append(f'<td>{html.escape(str(cell))}</td>')
                parts.append('</tr>')
            parts.append('</tbody>')

        parts.append('</table>')

        return '\n'.join(parts)


async def render_html(
    slides: dict[int, dict],
    pptx_data: dict,
    output_dir: Path,
    filename: str = "accessible.html"
) -> Path:
    """
    Render slides to semantic HTML.

    Args:
        slides: Dictionary of analyzed slide data
        pptx_data: Original PPTX data
        output_dir: Output directory
        filename: Output filename

    Returns:
        Path to generated HTML file
    """
    config = get_config()

    def _sync_render():
        renderer = HTMLRenderer(
            lang=config.pdfua.default_lang,
            title="Presentation"
        )
        return renderer.render_document(slides, pptx_data)

    loop = asyncio.get_event_loop()
    html_content = await loop.run_in_executor(None, _sync_render)

    output_path = output_dir / filename
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_content, encoding='utf-8')

    logger.info(f"Rendered HTML: {output_path}")
    return output_path
