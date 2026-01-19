"""
Prompt templates for VLM chain-of-density analysis.
"""

OBSERVATION_PROMPT = """Analyze this presentation slide (slide {slide_num}).

Provide brief observations in 4-6 lines covering:
1. Layout type (single column, multi-column, grid, etc.)
2. Main visual elements (charts, images, diagrams)
3. Text hierarchy (title, headings, body text)
4. Any charts/graphs and their type (bar, line, pie, etc.)
5. Overall content topic

Be concise and factual. Do not interpret or elaborate."""


SEMANTIC_PROMPT = """You are analyzing slide {slide_num} of a presentation for accessibility conversion to PDF/UA.

## Your Observation
{observation}

## Evidence from OCR and PPTX parsing
{evidence_context}

## Task
Generate a structured JSON representation of this slide for accessible HTML conversion.

## CRITICAL RULES
1. **NO INVENTION**: Every text, number, name, or date MUST come from the evidence above
2. **EVIDENCE REFS**: Every content item must have an "evidence_refs" array citing sources
   - Use format: "ocr:block_id" or "pptx:shape_id" or "chart:series_name"
3. **CHARTS**: For chart descriptions, ONLY use values from the evidence
   - Never invent percentages, trends, or comparisons not in the data
   - If unsure about a claim, omit it or mark as uncertain
4. **WARNINGS**: Add items to "warnings" array for anything uncertain

## Output Schema
Return valid JSON with this structure:
```json
{{
  "title": {{
    "text": "...",
    "evidence_refs": ["pptx:123"]
  }},
  "content_blocks": [
    {{
      "type": "heading|paragraph|list|quote",
      "level": 1-6 (for headings),
      "text": "...",
      "items": ["..."] (for lists),
      "evidence_refs": ["ocr:0", "pptx:45"]
    }}
  ],
  "figures": [
    {{
      "type": "image|chart|diagram|decorative",
      "alt_text": "Brief description (1 sentence)",
      "longdesc": "Detailed description for complex figures",
      "is_decorative": false,
      "evidence_refs": ["chart:sales"]
    }}
  ],
  "tables": [
    {{
      "caption": "...",
      "headers": ["col1", "col2"],
      "rows": [["cell", "cell"]],
      "evidence_refs": ["pptx:67"]
    }}
  ],
  "reading_order": ["title", "block_0", "figure_0", ...],
  "warnings": ["Any uncertainties or issues"],
  "language": "de|en"
}}
```

Generate the JSON now:"""


ORDER_ONLY_PROMPT = """Analyze the reading order of text blocks on this slide.

## Text Blocks
{blocks_summary}

Given these text blocks with their positions (bbox format: [x1, y1, x2, y2] in 0-1000 scale):

Determine the correct reading order for accessibility.

Return JSON:
```json
{{
  "reading_order": ["block_id_1", "block_id_2", ...],
  "role_hints": {{
    "block_id": "title|heading|body|footer|caption"
  }},
  "confidence": 0.0-1.0
}}
```"""


CHART_DESCRIPTION_PROMPT = """Describe this chart for accessibility.

## Chart Data
Type: {chart_type}
Title: {chart_title}
Series: {series_summary}
Categories: {categories}
Value range: {value_min} to {value_max}

## Rules
1. ONLY use the data values provided above
2. Do NOT invent trends, percentages, or comparisons not supported by the data
3. Be factual and precise
4. Mention the chart type, what it shows, and key data points

Write a clear, accessible description (2-4 sentences):"""


REPAIR_PROMPT = """The previous analysis had an error that needs correction.

## Error
{error_type}: {error_message}

## Previous Content
{previous_content}

## Evidence
{evidence_context}

Please provide a corrected version that:
1. Fixes the identified error
2. Only uses data from the evidence
3. Maintains proper evidence_refs

Return corrected JSON:"""
