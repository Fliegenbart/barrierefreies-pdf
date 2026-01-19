"""Evidence extraction modules."""

from .pptx_parse import parse_pptx
from .styles import analyze_styles, compare_text_sources
from .render_lo import (
    render_pptx_to_pdf,
    startup_listener,
    shutdown_listener,
    LibreOfficeListener,
)
from .render_pdf_png import stream_pdf_to_pngs, render_page, get_pdf_page_count
from .ocr import run_ocr, shutdown_ocr
from .evidence_pack import build_evidence_pack

__all__ = [
    "parse_pptx",
    "analyze_styles",
    "compare_text_sources",
    "render_pptx_to_pdf",
    "startup_listener",
    "shutdown_listener",
    "LibreOfficeListener",
    "stream_pdf_to_pngs",
    "render_page",
    "get_pdf_page_count",
    "run_ocr",
    "shutdown_ocr",
    "build_evidence_pack",
]
