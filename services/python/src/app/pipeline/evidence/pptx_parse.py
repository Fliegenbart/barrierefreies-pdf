"""
Deep PPTX parsing - extracts shapes, text runs, tables, charts with z-order.
Uses python-pptx for OOXML parsing.
"""

import asyncio
from pathlib import Path
from typing import Any, Optional
from dataclasses import dataclass, field, asdict
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from pptx import Presentation
from pptx.util import Emu, Pt
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.shapes.base import BaseShape
from pptx.shapes.group import GroupShape
from pptx.shapes.graphfrm import GraphicFrame

from ...safe_logging import get_logger


logger = get_logger("pptx_parse")


@dataclass
class BBox:
    """Bounding box in EMUs (English Metric Units)."""
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def to_dict(self) -> dict:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
            "right": self.right,
            "bottom": self.bottom,
        }


@dataclass
class TextRun:
    """A single text run with formatting."""
    shape_id: int
    run_id: int
    text: str
    font_name: Optional[str] = None
    font_size: Optional[float] = None  # Points
    bold: bool = False
    italic: bool = False
    underline: bool = False
    lang_hint: Optional[str] = None
    paragraph_idx: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ShapeData:
    """Parsed shape data with all metadata."""
    shape_id: int
    shape_type: str
    name: str
    bbox: BBox
    z_order: int
    is_group: bool = False
    parent_group_id: Optional[int] = None
    group_path: str = ""
    is_placeholder: bool = False
    placeholder_type: Optional[str] = None
    has_text: bool = False
    text_runs: list[TextRun] = field(default_factory=list)
    rotation: float = 0.0
    hidden: bool = False

    def to_dict(self) -> dict:
        return {
            **{k: v for k, v in asdict(self).items() if k != "bbox" and k != "text_runs"},
            "bbox": self.bbox.to_dict(),
            "text_runs": [r.to_dict() for r in self.text_runs],
        }


@dataclass
class TableCell:
    """Table cell data."""
    row: int
    col: int
    text: str
    rowspan: int = 1
    colspan: int = 1
    is_header: bool = False


@dataclass
class TableData:
    """Parsed table data."""
    shape_id: int
    bbox: BBox
    rows: int
    cols: int
    cells: list[TableCell] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "shape_id": self.shape_id,
            "bbox": self.bbox.to_dict(),
            "rows": self.rows,
            "cols": self.cols,
            "cells": [asdict(c) for c in self.cells],
        }


@dataclass
class ChartSeries:
    """Chart data series."""
    name: str
    values: list[float]
    categories: list[str] = field(default_factory=list)


@dataclass
class ChartData:
    """Parsed chart data."""
    chart_id: int
    shape_id: int
    chart_type: str
    title: Optional[str] = None
    x_axis_label: Optional[str] = None
    y_axis_label: Optional[str] = None
    series: list[ChartSeries] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    # Derived metrics for hallucination checking
    value_min: Optional[float] = None
    value_max: Optional[float] = None
    value_sum: Optional[float] = None
    deltas: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "chart_id": self.chart_id,
            "shape_id": self.shape_id,
            "chart_type": self.chart_type,
            "title": self.title,
            "x_axis_label": self.x_axis_label,
            "y_axis_label": self.y_axis_label,
            "series": [
                {"name": s.name, "values": s.values, "categories": s.categories}
                for s in self.series
            ],
            "categories": self.categories,
            "derived_metrics": {
                "min": self.value_min,
                "max": self.value_max,
                "sum": self.value_sum,
                "deltas": self.deltas,
            },
        }


@dataclass
class SlideData:
    """All data extracted from a single slide."""
    slide_num: int
    width: int  # EMUs
    height: int  # EMUs
    shapes: list[ShapeData] = field(default_factory=list)
    tables: list[TableData] = field(default_factory=list)
    charts: list[ChartData] = field(default_factory=list)
    notes: str = ""
    background_color: Optional[str] = None
    has_background_image: bool = False

    def to_dict(self) -> dict:
        return {
            "slide_num": self.slide_num,
            "width": self.width,
            "height": self.height,
            "shapes": [s.to_dict() for s in self.shapes],
            "tables": [t.to_dict() for t in self.tables],
            "charts": [c.to_dict() for c in self.charts],
            "notes": self.notes,
            "background_color": self.background_color,
            "has_background_image": self.has_background_image,
        }


def _extract_text_runs(shape: BaseShape, shape_id: int) -> list[TextRun]:
    """Extract text runs from a shape with formatting info."""
    runs = []

    if not hasattr(shape, "text_frame"):
        return runs

    try:
        text_frame = shape.text_frame
        run_id = 0

        for para_idx, paragraph in enumerate(text_frame.paragraphs):
            for run in paragraph.runs:
                if not run.text.strip():
                    continue

                font = run.font
                text_run = TextRun(
                    shape_id=shape_id,
                    run_id=run_id,
                    text=run.text,
                    font_name=font.name if font.name else None,
                    font_size=font.size.pt if font.size else None,
                    bold=font.bold if font.bold is not None else False,
                    italic=font.italic if font.italic is not None else False,
                    underline=font.underline if font.underline else False,
                    paragraph_idx=para_idx,
                )
                runs.append(text_run)
                run_id += 1

    except Exception as e:
        logger.debug(f"Error extracting text from shape {shape_id}: {e}")

    return runs


def _get_shape_type_name(shape: BaseShape) -> str:
    """Get human-readable shape type."""
    try:
        if isinstance(shape, GroupShape):
            return "group"
        if isinstance(shape, GraphicFrame):
            if shape.has_table:
                return "table"
            if shape.has_chart:
                return "chart"
            return "graphic_frame"
        if hasattr(shape, "shape_type"):
            return shape.shape_type.name if shape.shape_type else "unknown"
    except Exception:
        pass
    return "unknown"


def _parse_shape(
    shape: BaseShape,
    z_order: int,
    parent_group_id: Optional[int] = None,
    group_path: str = ""
) -> tuple[ShapeData, list[ShapeData]]:
    """
    Parse a shape and return ShapeData plus any child shapes (for groups).

    Returns:
        Tuple of (main_shape, child_shapes)
    """
    shape_id = shape.shape_id
    children = []

    bbox = BBox(
        left=shape.left if shape.left else 0,
        top=shape.top if shape.top else 0,
        width=shape.width if shape.width else 0,
        height=shape.height if shape.height else 0,
    )

    is_group = isinstance(shape, GroupShape)
    is_placeholder = shape.is_placeholder if hasattr(shape, "is_placeholder") else False
    placeholder_type = None

    if is_placeholder and hasattr(shape, "placeholder_format"):
        try:
            placeholder_type = shape.placeholder_format.type.name
        except Exception:
            pass

    # Extract text runs
    text_runs = _extract_text_runs(shape, shape_id)

    shape_data = ShapeData(
        shape_id=shape_id,
        shape_type=_get_shape_type_name(shape),
        name=shape.name or f"Shape_{shape_id}",
        bbox=bbox,
        z_order=z_order,
        is_group=is_group,
        parent_group_id=parent_group_id,
        group_path=group_path,
        is_placeholder=is_placeholder,
        placeholder_type=placeholder_type,
        has_text=len(text_runs) > 0,
        text_runs=text_runs,
        rotation=shape.rotation if hasattr(shape, "rotation") else 0.0,
    )

    # Recursively parse group children
    if is_group:
        child_group_path = f"{group_path}/{shape_id}" if group_path else f"g{shape_id}"
        for child_z, child_shape in enumerate(shape.shapes):
            child_data, grandchildren = _parse_shape(
                child_shape,
                z_order=child_z,
                parent_group_id=shape_id,
                group_path=child_group_path
            )
            children.append(child_data)
            children.extend(grandchildren)

    return shape_data, children


def _parse_table(shape: GraphicFrame) -> Optional[TableData]:
    """Parse a table shape."""
    if not shape.has_table:
        return None

    try:
        table = shape.table
        bbox = BBox(
            left=shape.left or 0,
            top=shape.top or 0,
            width=shape.width or 0,
            height=shape.height or 0,
        )

        cells = []
        for row_idx, row in enumerate(table.rows):
            for col_idx, cell in enumerate(row.cells):
                # Check for merged cells
                # Note: python-pptx doesn't expose merge info directly
                cells.append(TableCell(
                    row=row_idx,
                    col=col_idx,
                    text=cell.text or "",
                    is_header=(row_idx == 0),  # Assume first row is header
                ))

        return TableData(
            shape_id=shape.shape_id,
            bbox=bbox,
            rows=len(table.rows),
            cols=len(table.columns),
            cells=cells,
        )

    except Exception as e:
        logger.warning(f"Error parsing table: {e}")
        return None


def _parse_chart(shape: GraphicFrame, chart_counter: int) -> Optional[ChartData]:
    """Parse a chart shape."""
    if not shape.has_chart:
        return None

    try:
        chart = shape.chart

        # Get chart type
        chart_type = "unknown"
        if hasattr(chart, "chart_type"):
            chart_type = str(chart.chart_type).split(".")[-1].lower()

        # Extract title
        title = None
        if chart.has_title and chart.chart_title:
            title = chart.chart_title.text_frame.text if chart.chart_title.has_text_frame else None

        # Extract series data
        series_list = []
        all_values = []

        for series in chart.series:
            values = list(series.values) if series.values else []
            all_values.extend([v for v in values if v is not None])

            series_list.append(ChartSeries(
                name=series.name or f"Series {len(series_list) + 1}",
                values=values,
            ))

        # Extract categories
        categories = []
        if hasattr(chart, "plots") and chart.plots:
            try:
                categories = list(chart.plots[0].categories)
            except Exception:
                pass

        # Compute derived metrics
        value_min = min(all_values) if all_values else None
        value_max = max(all_values) if all_values else None
        value_sum = sum(all_values) if all_values else None

        # Compute deltas between consecutive values
        deltas = []
        for series in series_list:
            vals = [v for v in series.values if v is not None]
            for i in range(1, len(vals)):
                if vals[i - 1] != 0:
                    delta_pct = ((vals[i] - vals[i - 1]) / abs(vals[i - 1])) * 100
                    deltas.append({
                        "series": series.name,
                        "from_idx": i - 1,
                        "to_idx": i,
                        "delta_pct": round(delta_pct, 2),
                    })

        return ChartData(
            chart_id=chart_counter,
            shape_id=shape.shape_id,
            chart_type=chart_type,
            title=title,
            series=series_list,
            categories=categories,
            value_min=value_min,
            value_max=value_max,
            value_sum=value_sum,
            deltas=deltas,
        )

    except Exception as e:
        logger.warning(f"Error parsing chart: {e}")
        return None


def _parse_slide(slide, slide_num: int, slide_width: int, slide_height: int) -> SlideData:
    """Parse a single slide."""
    slide_data = SlideData(
        slide_num=slide_num,
        width=slide_width,
        height=slide_height,
    )

    chart_counter = 0

    # Parse shapes with z-order
    for z_order, shape in enumerate(slide.shapes):
        shape_data, children = _parse_shape(shape, z_order)
        slide_data.shapes.append(shape_data)
        slide_data.shapes.extend(children)

        # Check for tables and charts
        if isinstance(shape, GraphicFrame):
            if shape.has_table:
                table = _parse_table(shape)
                if table:
                    slide_data.tables.append(table)

            if shape.has_chart:
                chart = _parse_chart(shape, chart_counter)
                if chart:
                    slide_data.charts.append(chart)
                    chart_counter += 1

    # Parse speaker notes
    if slide.has_notes_slide:
        try:
            notes_slide = slide.notes_slide
            if notes_slide.notes_text_frame:
                slide_data.notes = notes_slide.notes_text_frame.text or ""
        except Exception as e:
            logger.debug(f"Error extracting notes: {e}")

    return slide_data


async def parse_pptx(pptx_path: Path) -> dict[str, Any]:
    """
    Parse a PPTX file and extract all structured data.

    Args:
        pptx_path: Path to the PPTX file

    Returns:
        Dictionary with all extracted data including slides, shapes, tables, charts
    """
    def _sync_parse():
        prs = Presentation(str(pptx_path))

        # Get presentation dimensions
        slide_width = prs.slide_width
        slide_height = prs.slide_height

        # Parse all slides
        slides_data = []
        for slide_num, slide in enumerate(prs.slides, start=1):
            slide_data = _parse_slide(slide, slide_num, slide_width, slide_height)
            slides_data.append(slide_data)

        # Collect all text for screenshot detection
        all_text = []
        for slide in slides_data:
            for shape in slide.shapes:
                for run in shape.text_runs:
                    all_text.append(run.text)

        return {
            "file_path": str(pptx_path),
            "slide_count": len(slides_data),
            "slide_width": slide_width,
            "slide_height": slide_height,
            "slides": [s.to_dict() for s in slides_data],
            "all_text_concat": " ".join(all_text),
        }

    # Run in thread pool to avoid blocking
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _sync_parse)

    logger.info(f"Parsed PPTX: {result['slide_count']} slides")
    return result
