"""
FastAPI application for PPTX to PDF/UA conversion.
"""

import asyncio
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .config import get_config
from .safe_logging import setup_logging, get_logger
from .jobs import get_job_manager, JobStatus, JobPhase
from .pipeline import get_orchestrator, init_event_bus, shutdown_event_bus
from .pipeline.evidence import startup_listener, shutdown_listener
from .pipeline.analysis import warmup_model, shutdown_model


logger = get_logger("api")


# Response models
class JobResponse(BaseModel):
    job_id: str
    status: str
    message: str


class JobStatusResponse(BaseModel):
    id: str
    status: str
    progress: dict
    result: Optional[dict] = None


class HealthResponse(BaseModel):
    status: str
    services: dict


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    # Startup
    setup_logging()
    logger.info("Starting voxdrop-pptx2pdfua API")

    # Initialize event bus
    await init_event_bus()

    # Start LibreOffice listener
    await startup_listener()

    # Warm up VLM model (optional, can be deferred)
    config = get_config()
    if not config.debug:
        try:
            await warmup_model()
        except Exception as e:
            logger.warning(f"VLM warmup failed (will load on first use): {e}")

    yield

    # Shutdown
    logger.info("Shutting down...")
    await shutdown_model()
    await shutdown_listener()
    await shutdown_event_bus()


app = FastAPI(
    title="voxdrop-pptx2pdfua",
    description="Convert PPTX presentations to accessible PDF/UA",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files directory
STATIC_DIR = Path(__file__).parent / "static"


@app.get("/", response_class=HTMLResponse)
async def root():
    """Serve the web UI."""
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return HTMLResponse(content=index_path.read_text(encoding="utf-8"))
    return HTMLResponse(content="<h1>voxdrop-pptx2pdfua</h1><p>API running. Upload via /convert</p>")


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint."""
    from .pipeline.render_out import check_service_health
    from .pipeline.validate import check_verapdf_available

    pdfua_ok = await check_service_health()
    verapdf_ok = await check_verapdf_available()

    return HealthResponse(
        status="ok" if pdfua_ok and verapdf_ok else "degraded",
        services={
            "pdfua_service": "ok" if pdfua_ok else "unavailable",
            "verapdf": "ok" if verapdf_ok else "unavailable",
        },
    )


@app.post("/convert", response_model=JobResponse)
async def convert_pptx(
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None
):
    """
    Upload a PPTX file for conversion to PDF/UA.

    Returns a job ID for tracking progress.
    """
    # Validate file
    if not file.filename or not file.filename.lower().endswith('.pptx'):
        raise HTTPException(400, "Only PPTX files are accepted")

    config = get_config()
    job_manager = get_job_manager()

    # Save uploaded file to temp location
    temp_dir = config.job.fallback_base / "uploads"
    temp_dir.mkdir(parents=True, exist_ok=True)

    import secrets
    temp_path = temp_dir / f"{secrets.token_hex(8)}_{file.filename}"

    try:
        content = await file.read()
        if len(content) > config.job.max_file_size_mb * 1024 * 1024:
            raise HTTPException(413, "File too large")

        temp_path.write_bytes(content)

        # Create job
        job = await job_manager.create_job(temp_path)

        # Start conversion in background
        background_tasks.add_task(_run_conversion, job.id)

        return JobResponse(
            job_id=job.id,
            status="accepted",
            message="Conversion started",
        )

    finally:
        # Clean up temp upload file
        if temp_path.exists():
            temp_path.unlink()


async def _run_conversion(job_id: str):
    """Background task to run the conversion pipeline."""
    job_manager = get_job_manager()
    orchestrator = get_orchestrator()

    job = await job_manager.get_job(job_id)
    if not job:
        logger.error(f"Job not found: {job_id}")
        return

    try:
        result = await orchestrator.run_pipeline(job)
        logger.info(f"Job {job_id} completed: success={result.success}")

    except Exception as e:
        logger.error(f"Job {job_id} failed: {e}")
        await job_manager.update_status(job_id, JobStatus.FAILED)


@app.get("/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    """Get the status of a conversion job."""
    job_manager = get_job_manager()
    job = await job_manager.get_job(job_id)

    if not job:
        raise HTTPException(404, "Job not found")

    return JobStatusResponse(**job.to_dict())


@app.get("/jobs/{job_id}/download")
async def download_result(job_id: str):
    """Download the converted PDF/UA file."""
    job_manager = get_job_manager()
    job = await job_manager.get_job(job_id)

    if not job:
        raise HTTPException(404, "Job not found")

    if job.status != JobStatus.COMPLETED:
        raise HTTPException(400, f"Job not completed: {job.status.value}")

    if not job.result or not job.result.output_pdf:
        raise HTTPException(404, "Output file not found")

    pdf_path = Path(job.result.output_pdf)
    if not pdf_path.exists():
        raise HTTPException(404, "Output file not found")

    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=f"accessible_{job_id[:8]}.pdf",
    )


@app.get("/jobs/{job_id}/report")
async def get_report(job_id: str, format: str = "json"):
    """Get the processing report for a job."""
    job_manager = get_job_manager()
    job = await job_manager.get_job(job_id)

    if not job:
        raise HTTPException(404, "Job not found")

    if job.status not in (JobStatus.COMPLETED, JobStatus.FAILED):
        raise HTTPException(400, f"Job not finished: {job.status.value}")

    # Find report files
    if job.workspace:
        report_json = job.workspace.output_dir / "report.json"
        report_html = job.workspace.output_dir / "report.html"

        if format == "html" and report_html.exists():
            return FileResponse(report_html, media_type="text/html")
        elif report_json.exists():
            import json
            return JSONResponse(json.loads(report_json.read_text()))

    raise HTTPException(404, "Report not found")


@app.delete("/jobs/{job_id}")
async def delete_job(job_id: str):
    """Delete a job and clean up its resources."""
    job_manager = get_job_manager()
    job = await job_manager.get_job(job_id)

    if not job:
        raise HTTPException(404, "Job not found")

    await job_manager.cleanup_job(job_id)

    return {"message": "Job deleted"}


@app.get("/jobs")
async def list_jobs(status: Optional[str] = None, limit: int = 50):
    """List all jobs, optionally filtered by status."""
    job_manager = get_job_manager()

    status_filter = None
    if status:
        try:
            status_filter = JobStatus(status)
        except ValueError:
            raise HTTPException(400, f"Invalid status: {status}")

    jobs = await job_manager.list_jobs(status=status_filter, limit=limit)

    return {
        "jobs": [j.to_dict() for j in jobs],
        "total": len(jobs),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
