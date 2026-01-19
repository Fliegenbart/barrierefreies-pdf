"""
Client for the Java PDF/UA service (OpenHTMLtoPDF).
"""

import asyncio
import aiohttp
from pathlib import Path
from typing import Optional

from ...config import get_config
from ...safe_logging import get_logger


logger = get_logger("pdfua_client")


async def render_pdfua(
    html_path: Path,
    output_path: Path,
    title: str = "Presentation",
    lang: str = "de"
) -> Path:
    """
    Convert HTML to PDF/UA using the Java service.

    Args:
        html_path: Path to input HTML file
        output_path: Path for output PDF file
        title: Document title
        lang: Document language

    Returns:
        Path to generated PDF file
    """
    config = get_config().pdfua

    # Read HTML content
    html_content = html_path.read_text(encoding='utf-8')

    # Prepare request
    payload = {
        "html": html_content,
        "title": title,
        "lang": lang,
    }

    url = f"{config.service_url}{config.render_endpoint}"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=config.timeout)
            ) as response:
                if response.status != 200:
                    error_text = await response.text()
                    raise RuntimeError(
                        f"PDF/UA service returned {response.status}: {error_text}"
                    )

                # Write PDF to output path
                output_path.parent.mkdir(parents=True, exist_ok=True)
                pdf_bytes = await response.read()
                output_path.write_bytes(pdf_bytes)

                logger.info(f"Generated PDF/UA: {output_path} ({len(pdf_bytes)} bytes)")
                return output_path

    except aiohttp.ClientError as e:
        logger.error(f"Failed to connect to PDF/UA service: {e}")
        # Fallback: try local conversion if available
        return await _fallback_render(html_path, output_path, title, lang)


async def _fallback_render(
    html_path: Path,
    output_path: Path,
    title: str,
    lang: str
) -> Path:
    """
    Fallback PDF rendering using wkhtmltopdf or weasyprint.
    Note: This won't produce compliant PDF/UA, but provides a fallback.
    """
    logger.warning("Using fallback PDF rendering (not PDF/UA compliant)")

    # Try weasyprint first
    try:
        proc = await asyncio.create_subprocess_exec(
            "weasyprint",
            str(html_path),
            str(output_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        _, stderr = await proc.communicate()

        if proc.returncode == 0:
            logger.info(f"Fallback PDF generated: {output_path}")
            return output_path

        logger.warning(f"weasyprint failed: {stderr.decode()}")

    except FileNotFoundError:
        logger.warning("weasyprint not available")

    # Try wkhtmltopdf
    try:
        proc = await asyncio.create_subprocess_exec(
            "wkhtmltopdf",
            "--enable-local-file-access",
            str(html_path),
            str(output_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        _, stderr = await proc.communicate()

        if proc.returncode == 0:
            logger.info(f"Fallback PDF generated: {output_path}")
            return output_path

        logger.warning(f"wkhtmltopdf failed: {stderr.decode()}")

    except FileNotFoundError:
        logger.warning("wkhtmltopdf not available")

    raise RuntimeError("No PDF rendering method available")


async def check_service_health() -> bool:
    """Check if the PDF/UA service is healthy."""
    config = get_config().pdfua

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{config.service_url}/health",
                timeout=aiohttp.ClientTimeout(total=5)
            ) as response:
                return response.status == 200

    except Exception as e:
        logger.debug(f"PDF/UA service health check failed: {e}")
        return False
