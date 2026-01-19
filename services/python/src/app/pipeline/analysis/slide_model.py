"""
Pydantic models for slide analysis output.
Defines the schema for VLM output validation.
"""

from typing import Optional, Literal, Union
from pydantic import BaseModel, Field, field_validator


class EvidenceRef(BaseModel):
    """Reference to evidence source."""
    source: str  # "ocr", "pptx", "chart"
    id: str


class TitleBlock(BaseModel):
    """Slide title."""
    text: str
    evidence_refs: list[str] = Field(default_factory=list)


class ContentBlock(BaseModel):
    """A content block (heading, paragraph, list, etc.)."""
    type: Literal["heading", "paragraph", "list", "quote", "code"]
    text: Optional[str] = None
    level: Optional[int] = Field(None, ge=1, le=6)
    items: Optional[list[str]] = None
    evidence_refs: list[str] = Field(default_factory=list)

    @field_validator("level")
    @classmethod
    def validate_level(cls, v, info):
        if info.data.get("type") == "heading" and v is None:
            return 2  # Default heading level
        return v


class Figure(BaseModel):
    """An image, chart, or diagram."""
    type: Literal["image", "chart", "diagram", "decorative", "screenshot"]
    alt_text: str = ""
    longdesc: Optional[str] = None
    is_decorative: bool = False
    chart_type: Optional[str] = None
    evidence_refs: list[str] = Field(default_factory=list)

    @field_validator("alt_text")
    @classmethod
    def validate_alt(cls, v, info):
        if not info.data.get("is_decorative") and not v:
            return "Image"  # Fallback alt text
        return v


class TableCell(BaseModel):
    """A table cell."""
    text: str
    is_header: bool = False
    rowspan: int = 1
    colspan: int = 1


class Table(BaseModel):
    """A data table."""
    caption: Optional[str] = None
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class SlideModel(BaseModel):
    """Complete slide model for accessibility conversion."""
    slide_num: int = 0
    title: Optional[TitleBlock] = None
    content_blocks: list[ContentBlock] = Field(default_factory=list)
    figures: list[Figure] = Field(default_factory=list)
    tables: list[Table] = Field(default_factory=list)
    reading_order: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    language: str = "de"
    observation: Optional[str] = None
    validation_warnings: list[str] = Field(default_factory=list)

    class Config:
        extra = "allow"  # Allow additional fields


def validate_slide_model(data: dict) -> dict:
    """
    Validate slide data against the schema.

    Args:
        data: Raw dictionary from VLM output

    Returns:
        Validated and normalized dictionary

    Raises:
        ValidationError if data is invalid
    """
    # Handle nested structures that might be strings
    if isinstance(data.get("title"), str):
        data["title"] = {"text": data["title"], "evidence_refs": []}

    # Validate with Pydantic
    model = SlideModel(**data)

    return model.model_dump()


def create_empty_slide(slide_num: int) -> dict:
    """Create an empty slide model for error cases."""
    return SlideModel(
        slide_num=slide_num,
        warnings=["Failed to analyze slide content"],
    ).model_dump()
