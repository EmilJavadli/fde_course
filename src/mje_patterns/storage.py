"""Where analysis results are kept. In memory for now; a database later."""
from uuid import uuid4

from mje_patterns.models import CoverageResult
from mje_patterns.schemas import JobStatus


class ResultStore:
    def __init__(self) -> None:
        self._results: dict[str, CoverageResult] = {}
        self._by_key: dict[str, str] = {}

    def save(self, result: CoverageResult, idempotency_key: str | None = None) -> str:
        analysis_id = uuid4().hex
        self._results[analysis_id] = result
        if idempotency_key is not None:
            self._by_key[idempotency_key] = analysis_id
        return analysis_id

    def find_by_key(self, key: str) -> str | None:
        return self._by_key.get(key)

    def get(self, analysis_id: str) -> CoverageResult | None:
        return self._results.get(analysis_id)

    def list_ids(self, limit: int, offset: int = 0) -> list:
        return list(self._results)[offset:offset + limit]

    def delete(self, analysis_id: str) -> bool:
        return self._results.pop(analysis_id, None) is not None




class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, JobStatus] = {}

    def create(self) -> JobStatus:
        job = JobStatus(job_id=uuid4().hex, status="pending")
        self._jobs[job.job_id] = job
        return job

    def get(self, job_id: str) -> JobStatus | None:
        return self._jobs.get(job_id)

    def _update(self, job_id: str, **changes) -> None:
        self._jobs[job_id] = self._jobs[job_id].model_copy(update=changes)

    def mark_running(self, job_id: str) -> None:
        self._update(job_id, status="running")

    def mark_done(self, job_id: str, analysis_id: str) -> None:
        self._update(job_id, status="done", analysis_id=analysis_id)

    def mark_failed(self, job_id: str, error: str) -> None:
        self._update(job_id, status="failed", error=error)