"""Background analysis jobs: submit a file now, collect the result later."""
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Response, UploadFile, status

from mje_patterns.dependencies import JobsDep, SettingsDep, StoreDep, require_api_key
from mje_patterns.jobs import run_analysis_job
from mje_patterns.schemas import JobStatus
from mje_patterns.uploads import read_csv_upload

router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(require_api_key)])


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def create_job(file: UploadFile, background_tasks: BackgroundTasks, response: Response,
               jobs: JobsDep, store: StoreDep, settings: SettingsDep,
               min_occurrences: Annotated[int | None, Form(ge=2)] = None) -> JobStatus:
    df = read_csv_upload(file, settings)              # Bad files fail NOW, with 4xx
    job = jobs.create()
    background_tasks.add_task(run_analysis_job, job.job_id, df,
                              min_occurrences or settings.min_occurrences, jobs, store)
    response.headers["Location"] = f"/v1/jobs/{job.job_id}"
    return job


@router.get("/{job_id}")
def get_job(job_id: str, jobs: JobsDep) -> JobStatus:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return job         # TODO Task 3: 404 if the job doesn't exist