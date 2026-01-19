"""
PDF to PNG streaming renderer using Poppler (pdftoppm).
Emits events as each page is rendered for immediate downstream processing.
"""

import asyncio
from pathlib import Path
from typing import AsyncGenerator, Optional
import re

from ...safe_logging import get_logger
from ..bus import EventBus, EventType


logger = get_logger("render_pdf_png")

# Default DPI settings
HIRES_DPI = 300  # For OCR
PREVIEW_DPI = 150  # For VLM preview


async def get_pdf_page_count(pdf_path: Path) -> int:
    """Get the number of pages in a PDF using pdfinfo."""
    proc = await asyncio.create_subprocess_exec(
        "pdfinfo", str(pdf_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(f"pdfinfo failed: {stderr.decode()}")

    output = stdout.decode()
    for line in output.split('\n'):
        if line.startswith('Pages:'):
            return int(line.split(':')[1].strip())

    raise RuntimeError("Could not determine page count")


async def render_page(
    pdf_path: Path,
    page_num: int,
    output_dir: Path,
    dpi: int = HIRES_DPI,
    prefix: str = "slide"
) -> Path:
    """
    Render a single PDF page to PNG.

    Args:
        pdf_path: Path to PDF file
        page_num: Page number (1-indexed)
        output_dir: Output directory
        dpi: Resolution in DPI
        prefix: Output filename prefix

    Returns:
        Path to generated PNG
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    # pdftoppm uses 1-indexed pages
    # Output format: prefix-N.png where N is padded
    output_prefix = output_dir / f"{prefix}_{page_num:03d}"

    cmd = [
        "pdftoppm",
        "-png",
        "-r", str(dpi),
        "-f", str(page_num),
        "-l", str(page_num),
        "-singlefile",
        str(pdf_path),
        str(output_prefix),
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(f"pdftoppm failed for page {page_num}: {stderr.decode()}")

    output_path = Path(f"{output_prefix}.png")

    if not output_path.exists():
        raise RuntimeError(f"PNG not generated: {output_path}")

    return output_path


async def stream_pdf_to_pngs(
    pdf_path: Path,
    output_dir: Path,
    job_id: str,
    event_bus: EventBus,
    hires_dpi: int = HIRES_DPI,
    preview_dpi: int = PREVIEW_DPI,
    generate_preview: bool = True
) -> AsyncGenerator[tuple[int, Path], None]:
    """
    Stream PDF pages to PNG, emitting events as each page completes.

    This generator yields (page_num, png_path) tuples and emits
    SLIDE_PNG_READY events for each completed page, allowing
    downstream tasks (like OCR) to start immediately.

    Args:
        pdf_path: Path to PDF file
        output_dir: Output directory for PNGs
        job_id: Job ID for event emission
        event_bus: Event bus for emitting events
        hires_dpi: DPI for high-resolution images (OCR)
        preview_dpi: DPI for preview images (VLM)
        generate_preview: Whether to also generate preview images

    Yields:
        Tuples of (page_number, png_path)
    """
    page_count = await get_pdf_page_count(pdf_path)
    logger.info(f"PDF has {page_count} pages, starting streaming render")

    hires_dir = output_dir / "hires"
    preview_dir = output_dir / "preview" if generate_preview else None

    hires_dir.mkdir(parents=True, exist_ok=True)
    if preview_dir:
        preview_dir.mkdir(parents=True, exist_ok=True)

    for page_num in range(1, page_count + 1):
        try:
            # Render high-resolution PNG for OCR
            hires_path = await render_page(
                pdf_path, page_num, hires_dir,
                dpi=hires_dpi, prefix="slide"
            )

            # Optionally render preview for VLM
            preview_path = None
            if preview_dir:
                preview_path = await render_page(
                    pdf_path, page_num, preview_dir,
                    dpi=preview_dpi, prefix="preview"
                )

            # Emit event for immediate processing
            await event_bus.emit_simple(
                EventType.SLIDE_PNG_READY,
                job_id,
                slide_num=page_num,
                png_path=str(hires_path),
                preview_path=str(preview_path) if preview_path else None,
            )

            logger.debug(f"Rendered slide {page_num}/{page_count}")

            yield page_num, hires_path

        except Exception as e:
            logger.error(f"Failed to render page {page_num}: {e}")
            await event_bus.emit_simple(
                EventType.ERROR,
                job_id,
                slide_num=page_num,
                stage="render_png",
                error=str(e),
            )
            raise


async def render_all_pages(
    pdf_path: Path,
    output_dir: Path,
    dpi: int = HIRES_DPI
) -> list[Path]:
    """
    Render all PDF pages to PNG without streaming.

    Use this when you don't need immediate per-page events.

    Args:
        pdf_path: Path to PDF file
        output_dir: Output directory
        dpi: Resolution in DPI

    Returns:
        List of paths to generated PNGs
    """
    page_count = await get_pdf_page_count(pdf_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    paths = []
    for page_num in range(1, page_count + 1):
        path = await render_page(pdf_path, page_num, output_dir, dpi)
        paths.append(path)

    return paths


async def get_page_dimensions(png_path: Path) -> tuple[int, int]:
    """Get dimensions of a PNG image."""
    # Use identify from ImageMagick or PIL
    try:
        proc = await asyncio.create_subprocess_exec(
            "identify", "-format", "%wx%h", str(png_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode == 0:
            match = re.match(r"(\d+)x(\d+)", stdout.decode().strip())
            if match:
                return int(match.group(1)), int(match.group(2))
    except FileNotFoundError:
        pass

    # Fallback: read PNG header directly
    with open(png_path, 'rb') as f:
        f.seek(16)  # Skip PNG signature and IHDR chunk type
        import struct
        width, height = struct.unpack('>II', f.read(8))
        return width, height
