"""
Background Job System for Non-Blocking Calculations
UX戦略: ノンブロッキングUIアーキテクチャ
"""
import asyncio
from uuid import UUID, uuid4
from datetime import datetime
from typing import Dict, Any, Optional
from enum import Enum
from dataclasses import dataclass, field


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class Job:
    id: str
    job_type: str
    project_id: str
    status: JobStatus = JobStatus.PENDING
    progress: int = 0  # 0-100
    message: str = ""
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)


class JobStore:
    """
    In-memory job store for tracking background calculations.
    In production, this would be Redis or a database table.
    """
    _jobs: Dict[str, Job] = {}

    @classmethod
    def create_job(cls, job_type: str, project_id: str) -> Job:
        job_id = str(uuid4())
        job = Job(
            id=job_id,
            job_type=job_type,
            project_id=project_id,
        )
        cls._jobs[job_id] = job
        return job

    @classmethod
    def get_job(cls, job_id: str) -> Optional[Job]:
        return cls._jobs.get(job_id)

    @classmethod
    def update_job(
        cls,
        job_id: str,
        status: Optional[JobStatus] = None,
        progress: Optional[int] = None,
        message: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None
    ) -> Optional[Job]:
        job = cls._jobs.get(job_id)
        if not job:
            return None

        if status:
            job.status = status
        if progress is not None:
            job.progress = progress
        if message:
            job.message = message
        if result:
            job.result = result
        if error:
            job.error = error

        job.updated_at = datetime.now()
        return job

    @classmethod
    def get_jobs_for_project(cls, project_id: str) -> list[Job]:
        return [j for j in cls._jobs.values() if j.project_id == project_id]

    @classmethod
    def cleanup_old_jobs(cls, max_age_hours: int = 24):
        """Remove completed/failed jobs older than max_age_hours."""
        now = datetime.now()
        to_remove = []
        for job_id, job in cls._jobs.items():
            if job.status in (JobStatus.COMPLETED, JobStatus.FAILED):
                age = (now - job.created_at).total_seconds() / 3600
                if age > max_age_hours:
                    to_remove.append(job_id)
        for job_id in to_remove:
            del cls._jobs[job_id]
