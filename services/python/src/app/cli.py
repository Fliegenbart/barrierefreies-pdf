"""
Command-line interface for PPTX to PDF/UA conversion.
"""

import asyncio
import sys
from pathlib import Path
from typing import Optional

import click

from .config import get_config, Config
from .safe_logging import setup_logging, get_logger
from .jobs import get_job_manager, JobStatus
from .pipeline import get_orchestrator, init_event_bus, shutdown_event_bus
from .pipeline.evidence import startup_listener, shutdown_listener


logger = get_logger("cli")


@click.group()
@click.option('--debug', is_flag=True, help='Enable debug mode')
@click.pass_context
def cli(ctx, debug):
    """voxdrop-pptx2pdfua: Convert PPTX to accessible PDF/UA."""
    ctx.ensure_object(dict)
    ctx.obj['debug'] = debug

    if debug:
        import os
        os.environ['VD_DEBUG'] = 'true'
        os.environ['VD_LOG_LEVEL'] = 'DEBUG'


@cli.command()
@click.argument('input_file', type=click.Path(exists=True, path_type=Path))
@click.option('-o', '--output', type=click.Path(path_type=Path), help='Output PDF path')
@click.option('--no-validate', is_flag=True, help='Skip veraPDF validation')
@click.option('--lang', default='de', help='Document language (default: de)')
@click.pass_context
def convert(ctx, input_file: Path, output: Optional[Path], no_validate: bool, lang: str):
    """Convert a PPTX file to PDF/UA."""
    asyncio.run(_convert_async(input_file, output, no_validate, lang, ctx.obj['debug']))


async def _convert_async(
    input_file: Path,
    output: Optional[Path],
    no_validate: bool,
    lang: str,
    debug: bool
):
    """Async conversion implementation."""
    setup_logging()

    click.echo(f"Converting: {input_file}")

    # Initialize services
    await init_event_bus()
    await startup_listener()

    try:
        job_manager = get_job_manager()
        orchestrator = get_orchestrator()

        # Create job
        job = await job_manager.create_job(input_file)
        click.echo(f"Job ID: {job.id}")

        # Progress callback
        def progress_callback(phase, slide, total):
            if total > 0:
                pct = (slide / total) * 100
                click.echo(f"\r  {phase}: {slide}/{total} ({pct:.0f}%)", nl=False)

        # Run pipeline
        result = await orchestrator.run_pipeline(job)

        click.echo()  # Newline after progress

        if result.success:
            click.secho("Conversion successful!", fg='green')

            if result.pdfua_compliant:
                click.secho("PDF/UA compliant", fg='green')
            else:
                click.secho("PDF/UA validation failed", fg='yellow')
                click.echo(f"  Errors: {len(result.verapdf_errors)}")

            # Copy output if path specified
            if output and result.output_pdf:
                import shutil
                shutil.copy2(result.output_pdf, output)
                click.echo(f"Output: {output}")
            elif result.output_pdf:
                click.echo(f"Output: {result.output_pdf}")

            click.echo(f"Processing time: {result.processing_time_seconds:.1f}s")

        else:
            click.secho("Conversion failed!", fg='red')
            for warning in result.warnings[:5]:
                click.echo(f"  - {warning}")

            sys.exit(1)

    finally:
        await shutdown_listener()
        await shutdown_event_bus()


@cli.command()
@click.argument('pdf_file', type=click.Path(exists=True, path_type=Path))
def validate(pdf_file: Path):
    """Validate a PDF file against PDF/UA with veraPDF."""
    asyncio.run(_validate_async(pdf_file))


async def _validate_async(pdf_file: Path):
    """Async validation implementation."""
    setup_logging()

    from .pipeline.validate import validate_pdf

    click.echo(f"Validating: {pdf_file}")

    result = await validate_pdf(pdf_file)

    if result['passed']:
        click.secho("PASSED: PDF/UA compliant", fg='green')
    else:
        click.secho("FAILED: Not PDF/UA compliant", fg='red')

    click.echo(f"Profile: {result['profile']}")
    click.echo(f"Errors: {result['error_count']}")
    click.echo(f"Warnings: {result['warning_count']}")

    if result['errors']:
        click.echo("\nErrors:")
        for error in result['errors'][:10]:
            click.echo(f"  [{error['rule_id']}] {error['message'][:80]}")

    sys.exit(0 if result['passed'] else 1)


@cli.command()
@click.option('--host', default='0.0.0.0', help='Host to bind to')
@click.option('--port', default=8000, help='Port to bind to')
@click.option('--workers', default=1, help='Number of workers')
def serve(host: str, port: int, workers: int):
    """Start the API server."""
    import uvicorn

    click.echo(f"Starting server on {host}:{port}")

    uvicorn.run(
        "app.api:app",
        host=host,
        port=port,
        workers=workers,
        reload=False,
    )


@cli.command()
def info():
    """Show configuration and system information."""
    config = get_config()

    click.echo("voxdrop-pptx2pdfua Configuration")
    click.echo("=" * 40)

    click.echo(f"\nGPU Settings:")
    click.echo(f"  Device: {config.gpu.device}")
    click.echo(f"  Model: {config.gpu.vlm_model}")
    click.echo(f"  Quantization: {config.gpu.quantization}")

    click.echo(f"\nOCR Settings:")
    click.echo(f"  Engine: {config.ocr.engine}")
    click.echo(f"  GPU: {config.ocr.use_gpu}")
    click.echo(f"  Languages: {config.ocr.lang}")

    click.echo(f"\nPipeline Settings:")
    click.echo(f"  OCR Workers: {config.pipeline.ocr_workers}")
    click.echo(f"  VLM Workers: {config.pipeline.vlm_workers}")
    click.echo(f"  Max Repair Iterations: {config.pipeline.max_repair_iterations}")

    click.echo(f"\nSecurity Settings:")
    click.echo(f"  Safe Logging: {config.security.safe_logging}")
    click.echo(f"  Secure Delete: {config.security.secure_delete}")

    # Check services
    click.echo(f"\nService Status:")

    async def check_services():
        from .pipeline.validate import check_verapdf_available
        from .pipeline.render_out import check_service_health

        verapdf = await check_verapdf_available()
        pdfua = await check_service_health()

        click.echo(f"  veraPDF: {'available' if verapdf else 'not found'}")
        click.echo(f"  PDF/UA Service: {'available' if pdfua else 'not available'}")

    asyncio.run(check_services())


def main():
    """Entry point."""
    cli(obj={})


if __name__ == '__main__':
    main()
