"""
Job lifecycle management with status tracking and output packaging.
"""

import asyncio
import zipfile
import json
import secrets
from pathlib import Path
from enum import Enum
from typing import Optional, Any
from dataclasses import dataclass, field, asdict
from datetime import datetime

from .tmpfs import JobWorkspace, get_workspace_manager
from ..config import get_config
from ..safe_logging import get_logger, log_event, sanitize_dict


class JobStatus(str, Enum):
    """Job execution status."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobPhase(str, Enum):
    """Current processing phase."""
    INIT = "init"
    PARSING = "parsing"
    RENDERING = "rendering"
    OCR = "ocr"
    ANALYSIS = "analysis"
    VLM = "vlm"
    OPTIMIZE = "optimize"
    QA = "qa"
    PDFUA = "pdfua"
    VALIDATE = "validate"
    REPAIR = "repair"
    FINALIZE = "finalize"


@dataclass
class JobProgress:
    """Progress tracking for a job."""
    phase: JobPhase = JobPhase.INIT
    total_slides: int = 0
    processed_slides: int = 0
    current_slide: int = 0
    repair_iteration: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def percentage(self) -> float:
        if self.total_slides == 0:
            return 0.0
        return (self.processed_slides / self.total_slides) * 100


@dataclass
class JobResult:
    """Final result of a completed job."""
    success: bool
    pdfua_compliant: bool
    output_pdf: Optional[Path] = None
    manifest_json: Optional[Path] = None
    report_json: Optional[Path] = None
    report_html: Optional[Path] = None
    accessible_html: Optional[Path] = None
    verapdf_errors: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    processing_time_seconds: float = 0.0


@dataclass
class Job:
    """Represents a conversion job."""
    id: str
    input_file: str
    workspace: Optional[JobWorkspace] = None
    status: JobStatus = JobStatus.PENDING
    progress: JobProgress = field(default_factory=JobProgress)
    result: Optional[JobResult] = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Convert job to dictionary for API responses."""
        return {
            "id": self.id,
            "input_file": Path(self.input_file).name,  # Only filename, no path
            "status": self.status.value,
            "progress": {
                "phase": self.progress.phase.value,
                "percentage": self.progress.percentage,
                "total_slides": self.progress.total_slides,
                "processed_slides": self.progress.processed_slides,
                "current_slide": self.progress.current_slide,
            },
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "result": self._result_dict() if self.result else None,
        }

    def _result_dict(self) -> Optional[dict]:
        if not self.result:
            return None
        return {
            "success": self.result.success,
            "pdfua_compliant": self.result.pdfua_compliant,
            "verapdf_errors_count": len(self.result.verapdf_errors),
            "warnings_count": len(self.result.warnings),
            "processing_time_seconds": self.result.processing_time_seconds,
        }


class JobManager:
    """Manages job lifecycle, persistence, and output packaging."""

    def __init__(self):
        self.config = get_config()
        self.logger = get_logger("job_manager")
        self._jobs: dict[str, Job] = {}
        self._lock = asyncio.Lock()
        self._workspace_manager = get_workspace_manager()

    async def create_job(
        self,
        input_file: Path,
        metadata: Optional[dict] = None
    ) -> Job:
        """Create a new conversion job."""
        job_id = secrets.token_urlsafe(16)

        # Validate input file
        if not input_file.exists():
            raise FileNotFoundError(f"Input file not found: {input_file}")

        suffix = input_file.suffix.lower()
        if suffix not in self.config.security.allowed_extensions:
            raise ValueError(f"File type not allowed: {suffix}")

        size_mb = input_file.stat().st_size / (1024 * 1024)
        if size_mb > self.config.job.max_file_size_mb:
            raise ValueError(f"File too large: {size_mb:.1f}MB > {self.config.job.max_file_size_mb}MB")

        # Create workspace
        workspace = await self._workspace_manager.create_workspace(job_id)

        # Copy input file to workspace
        import shutil
        dest_path = workspace.input_dir / input_file.name
        await asyncio.get_event_loop().run_in_executor(
            None, shutil.copy2, input_file, dest_path
        )

        job = Job(
            id=job_id,
            input_file=str(dest_path),
            workspace=workspace,
            metadata=metadata or {}
        )

        async with self._lock:
            self._jobs[job_id] = job

        log_event(self.logger, "info", "job_created",
                  job_id=job_id, input_file=input_file.name)

        return job

    async def get_job(self, job_id: str) -> Optional[Job]:
        """Get a job by ID."""
        async with self._lock:
            return self._jobs.get(job_id)

    async def update_status(
        self,
        job_id: str,
        status: JobStatus,
        phase: Optional[JobPhase] = None
    ) -> None:
        """Update job status and optionally the phase."""
        async with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return

            job.status = status
            if phase:
                job.progress.phase = phase

            if status == JobStatus.RUNNING and job.started_at is None:
                job.started_at = datetime.utcnow()
            elif status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
                job.completed_at = datetime.utcnow()

        log_event(self.logger, "info", "job_status_update",
                  job_id=job_id, status=status.value,
                  phase=phase.value if phase else None)

    async def update_progress(
        self,
        job_id: str,
        phase: Optional[JobPhase] = None,
        current_slide: Optional[int] = None,
        processed_slides: Optional[int] = None,
        total_slides: Optional[int] = None,
        warning: Optional[str] = None,
        error: Optional[str] = None
    ) -> None:
        """Update job progress."""
        async with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return

            if phase:
                job.progress.phase = phase
            if current_slide is not None:
                job.progress.current_slide = current_slide
            if processed_slides is not None:
                job.progress.processed_slides = processed_slides
            if total_slides is not None:
                job.progress.total_slides = total_slides
            if warning:
                job.progress.warnings.append(warning)
            if error:
                job.progress.errors.append(error)

    async def set_result(self, job_id: str, result: JobResult) -> None:
        """Set the final result for a job."""
        async with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job.result = result
                job.status = JobStatus.COMPLETED if result.success else JobStatus.FAILED
                job.completed_at = datetime.utcnow()

    async def package_output(self, job_id: str) -> Optional[Path]:
        """Package job outputs into a ZIP file."""
        job = await self.get_job(job_id)
        if not job or not job.workspace or not job.result:
            return None

        output_zip = self.config.job.output_base / f"{job_id}.zip"
        output_zip.parent.mkdir(parents=True, exist_ok=True)

        def _create_zip():
            with zipfile.ZipFile(output_zip, 'w', zipfile.ZIP_DEFLATED) as zf:
                # Add main outputs
                for attr in ['output_pdf', 'manifest_json', 'report_json',
                            'report_html', 'accessible_html']:
                    path = getattr(job.result, attr)
                    if path and Path(path).exists():
                        zf.write(path, Path(path).name)

                # Add job metadata
                meta = {
                    "job_id": job.id,
                    "created_at": job.created_at.isoformat(),
                    "completed_at": job.completed_at.isoformat() if job.completed_at else None,
                    "pdfua_compliant": job.result.pdfua_compliant,
                    "verapdf_errors_count": len(job.result.verapdf_errors),
                    "processing_time_seconds": job.result.processing_time_seconds,
                }
                zf.writestr("job_meta.json", json.dumps(meta, indent=2))

        await asyncio.get_event_loop().run_in_executor(None, _create_zip)

        log_event(self.logger, "info", "output_packaged",
                  job_id=job_id, output=str(output_zip))

        return output_zip

    async def cleanup_job(self, job_id: str) -> None:
        """Clean up job resources."""
        job = await self.get_job(job_id)
        if job and job.workspace:
            await self._workspace_manager.cleanup_workspace(job_id)

        async with self._lock:
            self._jobs.pop(job_id, None)

        log_event(self.logger, "info", "job_cleaned", job_id=job_id)

    async def list_jobs(
        self,
        status: Optional[JobStatus] = None,
        limit: int = 100
    ) -> list[Job]:
        """List jobs, optionally filtered by status."""
        async with self._lock:
            jobs = list(self._jobs.values())

        if status:
            jobs = [j for j in jobs if j.status == status]

        # Sort by creation time, newest first
        jobs.sort(key=lambda j: j.created_at, reverse=True)

        return jobs[:limit]

    async def cleanup_expired_jobs(self) -> int:
        """Clean up jobs that have exceeded TTL."""
        await self._workspace_manager.cleanup_expired()

        now = datetime.utcnow()
        ttl = self.config.job.ttl_seconds
        expired = []

        async with self._lock:
            for job_id, job in self._jobs.items():
                if job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
                    if job.completed_at:
                        age = (now - job.completed_at).total_seconds()
                        if age > ttl:
                            expired.append(job_id)

        for job_id in expired:
            await self.cleanup_job(job_id)

        return len(expired)


# Global job manager instance
_job_manager: Optional[JobManager] = None


def get_job_manager() -> JobManager:
    """Get or create the global job manager."""
    global _job_manager
    if _job_manager is None:
        _job_manager = JobManager()
    return _job_manager
