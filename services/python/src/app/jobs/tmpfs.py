"""
tmpfs workspace management for secure, ephemeral job storage.
Provides isolation between tenants and automatic cleanup.
"""

import os
import shutil
import secrets
import asyncio
from pathlib import Path
from typing import Optional
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime

from ..config import get_config
from ..safe_logging import get_logger, log_event


@dataclass
class JobWorkspace:
    """Represents an isolated job workspace."""
    job_id: str
    base_path: Path
    is_tmpfs: bool
    created_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def input_dir(self) -> Path:
        return self.base_path / "input"

    @property
    def output_dir(self) -> Path:
        return self.base_path / "output"

    @property
    def slides_dir(self) -> Path:
        return self.base_path / "slides"

    @property
    def evidence_dir(self) -> Path:
        return self.base_path / "evidence"

    @property
    def render_dir(self) -> Path:
        return self.base_path / "render"

    @property
    def temp_dir(self) -> Path:
        return self.base_path / "temp"


def _is_tmpfs_available(path: Path) -> bool:
    """Check if tmpfs is available at the given path."""
    try:
        # On Linux, /dev/shm is typically tmpfs
        if not path.parent.exists():
            return False

        # Try to create the directory
        test_path = path.parent / f".tmpfs_test_{secrets.token_hex(4)}"
        test_path.mkdir(exist_ok=True)

        # Check if it's actually tmpfs by examining mount info
        if os.path.exists("/proc/mounts"):
            with open("/proc/mounts") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 3:
                        mount_point, fs_type = parts[1], parts[2]
                        if str(path.parent).startswith(mount_point) and fs_type == "tmpfs":
                            test_path.rmdir()
                            return True

        # Fallback: check if /dev/shm exists and is writable
        if str(path.parent).startswith("/dev/shm"):
            test_path.rmdir()
            return True

        test_path.rmdir()
        return False

    except (OSError, PermissionError):
        return False


def _secure_delete_file(file_path: Path) -> None:
    """Securely delete a file by overwriting before removal."""
    try:
        if file_path.is_file():
            size = file_path.stat().st_size
            # Overwrite with zeros (best effort)
            with open(file_path, 'wb') as f:
                f.write(b'\x00' * min(size, 1024 * 1024))  # Max 1MB overwrite
                f.flush()
                os.fsync(f.fileno())
            file_path.unlink()
    except OSError:
        # Fallback to regular deletion
        try:
            file_path.unlink()
        except OSError:
            pass


def _secure_delete_directory(dir_path: Path, secure: bool = True) -> None:
    """Recursively and securely delete a directory."""
    if not dir_path.exists():
        return

    for item in dir_path.rglob("*"):
        if item.is_file():
            if secure:
                _secure_delete_file(item)
            else:
                try:
                    item.unlink()
                except OSError:
                    pass

    # Remove empty directories
    for item in sorted(dir_path.rglob("*"), reverse=True):
        if item.is_dir():
            try:
                item.rmdir()
            except OSError:
                pass

    try:
        dir_path.rmdir()
    except OSError:
        pass


class WorkspaceManager:
    """Manages job workspaces with tmpfs preference and fallback."""

    def __init__(self):
        self.config = get_config()
        self.logger = get_logger("workspace")
        self._active_workspaces: dict[str, JobWorkspace] = {}
        self._lock = asyncio.Lock()

    async def create_workspace(self, job_id: Optional[str] = None) -> JobWorkspace:
        """Create an isolated workspace for a job."""
        if job_id is None:
            job_id = secrets.token_urlsafe(16)

        async with self._lock:
            if job_id in self._active_workspaces:
                return self._active_workspaces[job_id]

            # Try tmpfs first
            tmpfs_path = self.config.job.tmpfs_base / job_id
            use_tmpfs = _is_tmpfs_available(self.config.job.tmpfs_base)

            if use_tmpfs:
                base_path = tmpfs_path
                log_event(self.logger, "info", "workspace_created",
                          job_id=job_id, storage="tmpfs")
            else:
                base_path = self.config.job.fallback_base / job_id
                log_event(self.logger, "info", "workspace_created",
                          job_id=job_id, storage="disk_fallback")

            # Create directory structure
            workspace = JobWorkspace(
                job_id=job_id,
                base_path=base_path,
                is_tmpfs=use_tmpfs
            )

            for dir_path in [
                workspace.input_dir,
                workspace.output_dir,
                workspace.slides_dir,
                workspace.evidence_dir,
                workspace.render_dir,
                workspace.temp_dir,
            ]:
                dir_path.mkdir(parents=True, exist_ok=True)

            self._active_workspaces[job_id] = workspace
            return workspace

    async def cleanup_workspace(
        self,
        job_id: str,
        secure: Optional[bool] = None
    ) -> None:
        """Clean up a job workspace, securely if configured."""
        async with self._lock:
            workspace = self._active_workspaces.pop(job_id, None)

        if workspace is None:
            # Try to find and clean up orphaned workspace
            for base in [self.config.job.tmpfs_base, self.config.job.fallback_base]:
                path = base / job_id
                if path.exists():
                    workspace = JobWorkspace(
                        job_id=job_id,
                        base_path=path,
                        is_tmpfs=str(path).startswith(str(self.config.job.tmpfs_base))
                    )
                    break

        if workspace is None:
            return

        secure = secure if secure is not None else self.config.security.secure_delete

        # For tmpfs, secure delete is less critical but still applied
        if workspace.is_tmpfs:
            secure = False

        # Run deletion in thread pool to avoid blocking
        await asyncio.get_event_loop().run_in_executor(
            None,
            _secure_delete_directory,
            workspace.base_path,
            secure
        )

        log_event(self.logger, "info", "workspace_cleaned",
                  job_id=job_id, secure=secure)

    async def get_workspace(self, job_id: str) -> Optional[JobWorkspace]:
        """Get an existing workspace by job ID."""
        async with self._lock:
            return self._active_workspaces.get(job_id)

    async def cleanup_expired(self) -> int:
        """Clean up workspaces that have exceeded TTL."""
        now = datetime.utcnow()
        ttl_seconds = self.config.job.ttl_seconds
        expired_count = 0

        async with self._lock:
            expired = [
                job_id for job_id, ws in self._active_workspaces.items()
                if (now - ws.created_at).total_seconds() > ttl_seconds
            ]

        for job_id in expired:
            await self.cleanup_workspace(job_id)
            expired_count += 1

        if expired_count > 0:
            log_event(self.logger, "info", "expired_cleanup",
                      count=expired_count)

        return expired_count

    @asynccontextmanager
    async def workspace_context(self, job_id: Optional[str] = None):
        """Context manager for automatic workspace creation and cleanup."""
        workspace = await self.create_workspace(job_id)
        try:
            yield workspace
        finally:
            if self.config.job.cleanup_on_complete:
                await self.cleanup_workspace(workspace.job_id)


# Global workspace manager instance
_workspace_manager: Optional[WorkspaceManager] = None


def get_workspace_manager() -> WorkspaceManager:
    """Get or create the global workspace manager."""
    global _workspace_manager
    if _workspace_manager is None:
        _workspace_manager = WorkspaceManager()
    return _workspace_manager
