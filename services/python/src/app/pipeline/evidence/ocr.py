"""
OCR module using PaddleOCR (CPU-only) with Tesseract fallback.
GPU is reserved exclusively for VLM inference.
"""

import asyncio
from pathlib import Path
from typing import Any, Optional
from dataclasses import dataclass, field

from ...config import get_config
from ...safe_logging import get_logger


logger = get_logger("ocr")


@dataclass
class OCRBlock:
    """A single OCR text block with bounding box."""
    block_id: int
    text: str
    bbox_px: list[int]  # [x1, y1, x2, y2] in pixels
    confidence: float
    angle: float = 0.0

    def to_dict(self) -> dict:
        return {
            "block_id": self.block_id,
            "text": self.text,
            "bbox_px": self.bbox_px,
            "confidence": self.confidence,
            "angle": self.angle,
        }


@dataclass
class OCRResult:
    """Complete OCR result for an image."""
    image_path: str
    image_width: int
    image_height: int
    blocks: list[OCRBlock] = field(default_factory=list)
    engine: str = "paddleocr"
    full_text: str = ""

    def to_dict(self) -> dict:
        return {
            "image_path": self.image_path,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "blocks": [b.to_dict() for b in self.blocks],
            "engine": self.engine,
            "full_text": self.full_text,
            "block_count": len(self.blocks),
        }


# Global PaddleOCR instance (lazy initialized)
_paddle_ocr: Optional[Any] = None
_paddle_lock = asyncio.Lock()


async def _get_paddle_ocr():
    """Get or create PaddleOCR instance (CPU-only)."""
    global _paddle_ocr

    async with _paddle_lock:
        if _paddle_ocr is None:
            config = get_config().ocr

            def _init_paddle():
                from paddleocr import PaddleOCR

                # CRITICAL: use_gpu=False to reserve GPU for VLM
                return PaddleOCR(
                    use_angle_cls=True,
                    lang='de',  # German + Latin
                    use_gpu=False,
                    det_db_thresh=config.det_db_thresh,
                    rec_batch_num=config.rec_batch_num,
                    show_log=False,
                )

            loop = asyncio.get_event_loop()
            _paddle_ocr = await loop.run_in_executor(None, _init_paddle)
            logger.info("PaddleOCR initialized (CPU-only)")

        return _paddle_ocr


async def _run_paddle_ocr(image_path: Path) -> OCRResult:
    """Run PaddleOCR on an image."""
    ocr = await _get_paddle_ocr()

    def _sync_ocr():
        result = ocr.ocr(str(image_path), cls=True)
        return result

    loop = asyncio.get_event_loop()
    raw_result = await loop.run_in_executor(None, _sync_ocr)

    # Get image dimensions
    width, height = await _get_image_dimensions(image_path)

    blocks = []
    all_text = []

    if raw_result and raw_result[0]:
        for block_id, line in enumerate(raw_result[0]):
            if not line:
                continue

            # PaddleOCR format: [[[x1,y1],[x2,y2],[x3,y3],[x4,y4]], (text, confidence)]
            points, (text, conf) = line

            # Convert quadrilateral to bbox
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            bbox = [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]

            blocks.append(OCRBlock(
                block_id=block_id,
                text=text,
                bbox_px=bbox,
                confidence=float(conf),
            ))
            all_text.append(text)

    return OCRResult(
        image_path=str(image_path),
        image_width=width,
        image_height=height,
        blocks=blocks,
        engine="paddleocr",
        full_text=" ".join(all_text),
    )


async def _run_tesseract_ocr(image_path: Path) -> OCRResult:
    """Run Tesseract OCR as fallback."""
    config = get_config().ocr

    # Get image dimensions
    width, height = await _get_image_dimensions(image_path)

    # Run tesseract with TSV output for bounding boxes
    cmd = [
        "tesseract",
        str(image_path),
        "stdout",
        "-l", config.lang.replace("+", "+"),
        "--psm", "3",  # Fully automatic page segmentation
        "tsv",
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(f"Tesseract failed: {stderr.decode()}")

    # Parse TSV output
    blocks = []
    all_text = []
    lines = stdout.decode().strip().split('\n')

    if len(lines) > 1:  # Skip header
        for block_id, line in enumerate(lines[1:]):
            parts = line.split('\t')
            if len(parts) >= 12:
                # TSV format: level, page, block, par, line, word, left, top, width, height, conf, text
                try:
                    left = int(parts[6])
                    top = int(parts[7])
                    w = int(parts[8])
                    h = int(parts[9])
                    conf = float(parts[10])
                    text = parts[11] if len(parts) > 11 else ""

                    if text.strip() and conf > 0:
                        blocks.append(OCRBlock(
                            block_id=block_id,
                            text=text,
                            bbox_px=[left, top, left + w, top + h],
                            confidence=conf / 100.0,  # Tesseract uses 0-100
                        ))
                        all_text.append(text)
                except (ValueError, IndexError):
                    continue

    return OCRResult(
        image_path=str(image_path),
        image_width=width,
        image_height=height,
        blocks=blocks,
        engine="tesseract",
        full_text=" ".join(all_text),
    )


async def _get_image_dimensions(image_path: Path) -> tuple[int, int]:
    """Get image dimensions efficiently."""
    # Try using identify (ImageMagick)
    try:
        proc = await asyncio.create_subprocess_exec(
            "identify", "-format", "%w %h", str(image_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode == 0:
            parts = stdout.decode().strip().split()
            if len(parts) == 2:
                return int(parts[0]), int(parts[1])
    except FileNotFoundError:
        pass

    # Fallback: read PNG header
    with open(image_path, 'rb') as f:
        f.seek(16)
        import struct
        width, height = struct.unpack('>II', f.read(8))
        return width, height


async def run_ocr(image_path: Path, force_engine: Optional[str] = None) -> dict:
    """
    Run OCR on an image file.

    Args:
        image_path: Path to the image file
        force_engine: Force specific engine ("paddleocr" or "tesseract")

    Returns:
        OCR result dictionary
    """
    config = get_config().ocr
    engine = force_engine or config.engine

    try:
        if engine == "paddleocr":
            result = await _run_paddle_ocr(image_path)
        else:
            result = await _run_tesseract_ocr(image_path)

        logger.debug(f"OCR completed: {len(result.blocks)} blocks from {image_path.name}")
        return result.to_dict()

    except Exception as e:
        logger.warning(f"OCR with {engine} failed: {e}, trying fallback")

        # Try fallback engine
        fallback = config.fallback_engine
        if fallback != engine:
            try:
                if fallback == "paddleocr":
                    result = await _run_paddle_ocr(image_path)
                else:
                    result = await _run_tesseract_ocr(image_path)

                logger.debug(f"Fallback OCR completed: {len(result.blocks)} blocks")
                return result.to_dict()

            except Exception as e2:
                logger.error(f"Fallback OCR also failed: {e2}")
                raise

        raise


async def shutdown_ocr() -> None:
    """Cleanup OCR resources."""
    global _paddle_ocr
    _paddle_ocr = None
    logger.info("OCR resources released")
