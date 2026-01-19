"""
LibreOffice rendering with persistent listener (warm start).
Uses UNO bridge for efficient PPTX to PDF conversion.
"""

import asyncio
import subprocess
from pathlib import Path
from typing import Optional
import time

from ...config import get_config
from ...safe_logging import get_logger


logger = get_logger("render_lo")


class LibreOfficeListener:
    """
    Manages a persistent LibreOffice listener process.

    The listener runs as a headless background process accepting UNO connections,
    allowing fast document conversion without startup overhead.
    """

    _instance: Optional["LibreOfficeListener"] = None

    def __init__(self):
        self.config = get_config().libreoffice
        self._process: Optional[subprocess.Popen] = None
        self._ready = False
        self._lock = asyncio.Lock()

    @classmethod
    def get_instance(cls) -> "LibreOfficeListener":
        """Get singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    async def ensure_running(self) -> bool:
        """Ensure the LibreOffice listener is running."""
        async with self._lock:
            if self._ready and self._process and self._process.poll() is None:
                return True

            await self._start_listener()
            return self._ready

    async def _start_listener(self) -> None:
        """Start the LibreOffice listener process."""
        # Kill any existing process
        if self._process:
            try:
                self._process.terminate()
                self._process.wait(timeout=5)
            except Exception:
                self._process.kill()

        # Start new listener
        cmd = [
            "soffice",
            "--headless",
            f"--accept=socket,host={self.config.host},port={self.config.port};urp;",
            "--norestore",
            "--nofirststartwizard",
            "--nologo",
        ]

        logger.info(f"Starting LibreOffice listener on {self.config.host}:{self.config.port}")

        self._process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # Wait for listener to be ready
        self._ready = await self._wait_for_ready()

        if self._ready:
            logger.info("LibreOffice listener is ready")
        else:
            logger.error("LibreOffice listener failed to start")

    async def _wait_for_ready(self) -> bool:
        """Wait for the listener to accept connections."""
        import socket

        start_time = time.time()
        timeout = self.config.startup_timeout

        while time.time() - start_time < timeout:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(1)
                result = sock.connect_ex((self.config.host, self.config.port))
                sock.close()

                if result == 0:
                    return True

            except Exception:
                pass

            await asyncio.sleep(0.5)

        return False

    async def shutdown(self) -> None:
        """Shutdown the listener."""
        async with self._lock:
            if self._process:
                self._process.terminate()
                try:
                    self._process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                self._process = None
            self._ready = False
            logger.info("LibreOffice listener shutdown")


async def render_pptx_to_pdf(
    input_path: Path,
    output_path: Path,
    use_listener: bool = True
) -> Path:
    """
    Convert PPTX to PDF using LibreOffice.

    Args:
        input_path: Path to PPTX file
        output_path: Desired output PDF path
        use_listener: Whether to use the persistent listener (recommended)

    Returns:
        Path to the generated PDF file
    """
    config = get_config().libreoffice

    output_path.parent.mkdir(parents=True, exist_ok=True)

    if use_listener:
        return await _render_via_listener(input_path, output_path, config)
    else:
        return await _render_direct(input_path, output_path, config)


async def _render_via_listener(
    input_path: Path,
    output_path: Path,
    config
) -> Path:
    """Render using the persistent UNO listener."""
    listener = LibreOfficeListener.get_instance()
    await listener.ensure_running()

    # Use unoconv or direct UNO for conversion
    # Fallback to unoconv if available
    cmd = [
        "unoconv",
        "-c", f"socket,host={config.host},port={config.port};urp;StarOffice.ComponentContext",
        "-f", "pdf",
        "-o", str(output_path.parent),
        str(input_path),
    ]

    logger.debug(f"Running unoconv: {' '.join(cmd)}")

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(),
            timeout=config.render_timeout
        )
    except asyncio.TimeoutError:
        proc.kill()
        raise TimeoutError(f"PDF rendering timed out after {config.render_timeout}s")

    if proc.returncode != 0:
        error_msg = stderr.decode() if stderr else "Unknown error"
        # Fallback to direct rendering
        logger.warning(f"unoconv failed ({error_msg}), falling back to direct rendering")
        return await _render_direct(input_path, output_path, config)

    # unoconv outputs to input filename with .pdf extension
    generated_pdf = input_path.with_suffix(".pdf")
    if generated_pdf.exists() and generated_pdf != output_path:
        generated_pdf.rename(output_path)
    elif not output_path.exists():
        # Check in output directory
        pdf_in_outdir = output_path.parent / f"{input_path.stem}.pdf"
        if pdf_in_outdir.exists():
            pdf_in_outdir.rename(output_path)

    if not output_path.exists():
        raise RuntimeError(f"PDF not generated: {output_path}")

    logger.info(f"Rendered PDF via listener: {output_path}")
    return output_path


async def _render_direct(
    input_path: Path,
    output_path: Path,
    config
) -> Path:
    """Render using direct LibreOffice invocation (slower startup)."""
    cmd = [
        "soffice",
        "--headless",
        "--convert-to", "pdf",
        "--outdir", str(output_path.parent),
        str(input_path),
    ]

    logger.debug(f"Running soffice directly: {' '.join(cmd)}")

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(),
            timeout=config.render_timeout
        )
    except asyncio.TimeoutError:
        proc.kill()
        raise TimeoutError(f"PDF rendering timed out after {config.render_timeout}s")

    if proc.returncode != 0:
        error_msg = stderr.decode() if stderr else "Unknown error"
        raise RuntimeError(f"PDF rendering failed: {error_msg}")

    # Find generated PDF
    generated_pdf = output_path.parent / f"{input_path.stem}.pdf"
    if generated_pdf.exists() and generated_pdf != output_path:
        generated_pdf.rename(output_path)

    if not output_path.exists():
        raise RuntimeError(f"PDF not generated: {output_path}")

    logger.info(f"Rendered PDF directly: {output_path}")
    return output_path


async def startup_listener() -> None:
    """Start the LibreOffice listener at application startup."""
    listener = LibreOfficeListener.get_instance()
    await listener.ensure_running()


async def shutdown_listener() -> None:
    """Shutdown the LibreOffice listener."""
    listener = LibreOfficeListener.get_instance()
    await listener.shutdown()
