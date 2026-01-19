"""
Qwen2.5-VL integration with chain-of-density prompting.
GPU-exclusive module - all inference runs through VLM semaphore.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Optional
from dataclasses import dataclass, field

from ...config import get_config
from ...safe_logging import get_logger
from .slide_model import SlideModel, validate_slide_model
from .prompts import OBSERVATION_PROMPT, SEMANTIC_PROMPT


logger = get_logger("vlm_qwen")


# Global model instance (lazy loaded)
_model = None
_processor = None
_model_lock = asyncio.Lock()


async def _load_model():
    """Load Qwen model with 4-bit quantization."""
    global _model, _processor

    async with _model_lock:
        if _model is not None:
            return

        config = get_config().gpu

        def _sync_load():
            import torch
            from transformers import Qwen2VLForConditionalGeneration, AutoProcessor

            logger.info(f"Loading Qwen model: {config.vlm_model}")

            # Configure quantization
            if config.quantization == "nf4":
                from transformers import BitsAndBytesConfig
                quantization_config = BitsAndBytesConfig(
                    load_in_4bit=True,
                    bnb_4bit_compute_dtype=torch.float16,
                    bnb_4bit_use_double_quant=True,
                    bnb_4bit_quant_type="nf4",
                )
            else:
                quantization_config = None

            model = Qwen2VLForConditionalGeneration.from_pretrained(
                config.vlm_model,
                torch_dtype=torch.float16,
                device_map="auto",
                quantization_config=quantization_config,
                trust_remote_code=True,
            )

            processor = AutoProcessor.from_pretrained(
                config.vlm_model,
                trust_remote_code=True,
            )

            logger.info("Qwen model loaded successfully")
            return model, processor

        loop = asyncio.get_event_loop()
        _model, _processor = await loop.run_in_executor(None, _sync_load)


async def _run_inference(
    image_path: Path,
    prompt: str,
    max_new_tokens: int = 1024
) -> str:
    """Run inference on the model."""
    await _load_model()

    def _sync_inference():
        import torch
        from PIL import Image

        # Load image
        image = Image.open(image_path).convert("RGB")

        # Prepare messages
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": image},
                    {"type": "text", "text": prompt},
                ],
            }
        ]

        # Process input
        text = _processor.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )

        inputs = _processor(
            text=[text],
            images=[image],
            return_tensors="pt",
            padding=True,
        )

        # Move to GPU
        inputs = {k: v.to(_model.device) for k, v in inputs.items()}

        # Generate
        with torch.no_grad():
            outputs = _model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=_processor.tokenizer.pad_token_id,
            )

        # Decode
        generated_ids = outputs[0][inputs["input_ids"].shape[1]:]
        response = _processor.decode(generated_ids, skip_special_tokens=True)

        return response.strip()

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _sync_inference)

    return result


def _build_evidence_context(evidence_pack: dict, layout_result: dict) -> str:
    """Build context string from evidence for the prompt."""
    lines = []

    # Reading order from layout
    reading_order = layout_result.get("reading_order", [])
    blocks_info = layout_result.get("blocks", {})

    lines.append("## Detected Text Blocks (in reading order):")
    for i, block_id in enumerate(reading_order[:30], 1):  # Limit to 30 blocks
        block = None
        for b in evidence_pack.get("blocks", []):
            if b.get("block_id") == block_id:
                block = b
                break

        if block:
            text = block.get("text", "")[:100]  # Truncate
            bbox = block.get("bbox_n", [])
            conf = block.get("confidence", 0)
            role = blocks_info.get(block_id, {}).get("role_hint", "body")

            lines.append(f"{i}. [{block_id}] role={role} bbox={bbox} conf={conf:.2f}")
            lines.append(f"   text: \"{text}\"")

    # Tables
    tables = evidence_pack.get("tables", [])
    if tables:
        lines.append("\n## Tables:")
        for i, table in enumerate(tables, 1):
            lines.append(f"Table {i}: {table.get('rows', 0)}x{table.get('cols', 0)}")
            # Add first row as preview
            cells = table.get("cells", [])
            header_cells = [c for c in cells if c.get("row") == 0]
            if header_cells:
                header_text = " | ".join(c.get("text", "")[:20] for c in header_cells)
                lines.append(f"   Header: {header_text}")

    # Charts
    charts = evidence_pack.get("charts", [])
    if charts:
        lines.append("\n## Charts:")
        for chart in charts:
            lines.append(f"Chart: {chart.get('chart_type', 'unknown')}")
            if title := chart.get("title"):
                lines.append(f"   Title: {title}")
            metrics = chart.get("derived_metrics", {})
            if metrics.get("min") is not None:
                lines.append(f"   Range: {metrics['min']} to {metrics['max']}")
            if metrics.get("deltas"):
                lines.append(f"   Deltas: {metrics['deltas'][:3]}")  # First 3 deltas

    # Notes
    if notes := evidence_pack.get("notes", ""):
        lines.append(f"\n## Speaker Notes:\n{notes[:500]}")

    return "\n".join(lines)


def _parse_json_response(response: str) -> dict:
    """Extract and parse JSON from model response."""
    # Try to find JSON block
    start_markers = ["```json", "```"]
    end_marker = "```"

    for marker in start_markers:
        if marker in response:
            start = response.find(marker) + len(marker)
            end = response.find(end_marker, start)
            if end > start:
                json_str = response[start:end].strip()
                try:
                    return json.loads(json_str)
                except json.JSONDecodeError:
                    pass

    # Try parsing entire response as JSON
    try:
        return json.loads(response)
    except json.JSONDecodeError:
        pass

    # Try finding JSON object
    for i, char in enumerate(response):
        if char == '{':
            depth = 1
            for j, c in enumerate(response[i + 1:], i + 1):
                if c == '{':
                    depth += 1
                elif c == '}':
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(response[i:j + 1])
                        except json.JSONDecodeError:
                            break
            break

    logger.warning("Failed to parse JSON from response")
    return {}


async def analyze_slide_vlm(
    evidence_pack: dict,
    layout_result: dict,
    png_path: Optional[Path] = None
) -> dict:
    """
    Analyze a slide using VLM with chain-of-density prompting.

    This implements the two-pass approach:
    1. OBSERVATION pass: Get visual observations (plain text)
    2. SEMANTIC pass: Generate structured output with evidence refs

    Args:
        evidence_pack: Evidence pack with OCR and PPTX data
        layout_result: Layout analysis result
        png_path: Path to slide PNG image

    Returns:
        Structured slide analysis result
    """
    if png_path is None:
        png_path = Path(evidence_pack.get("png_path", ""))

    if not png_path.exists():
        raise FileNotFoundError(f"Slide image not found: {png_path}")

    slide_num = evidence_pack.get("slide_num", 0)

    # Build evidence context
    evidence_context = _build_evidence_context(evidence_pack, layout_result)

    # PASS 1: OBSERVATION (Chain-of-Density)
    observation_prompt = OBSERVATION_PROMPT.format(
        slide_num=slide_num,
    )

    logger.debug(f"Running observation pass for slide {slide_num}")
    observation = await _run_inference(png_path, observation_prompt, max_new_tokens=300)
    logger.debug(f"Observation: {observation[:200]}...")

    # PASS 2: SEMANTIC JSON
    semantic_prompt = SEMANTIC_PROMPT.format(
        slide_num=slide_num,
        observation=observation,
        evidence_context=evidence_context,
    )

    logger.debug(f"Running semantic pass for slide {slide_num}")
    semantic_response = await _run_inference(png_path, semantic_prompt, max_new_tokens=2000)

    # Parse JSON response
    result = _parse_json_response(semantic_response)

    # Validate against schema
    if result:
        try:
            validated = validate_slide_model(result)
            result = validated
        except Exception as e:
            logger.warning(f"Schema validation failed: {e}")
            result["validation_warnings"] = [str(e)]

    # Add metadata
    result["slide_num"] = slide_num
    result["observation"] = observation
    result["vlm_raw_response"] = semantic_response[:1000]  # Truncate for logging

    return result


async def warmup_model() -> None:
    """Warm up the model by loading it."""
    logger.info("Warming up VLM model...")
    await _load_model()
    logger.info("VLM model ready")


async def shutdown_model() -> None:
    """Release model resources."""
    global _model, _processor

    async with _model_lock:
        if _model is not None:
            del _model
            del _processor
            _model = None
            _processor = None

            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

            logger.info("VLM model resources released")
