"""The work a background job does. Plain Python: no FastAPI here."""
import logging

import pandas as pd

from mje_patterns.fingerprints import analyze
from mje_patterns.storage import JobStore, ResultStore

logger = logging.getLogger(__name__)


def run_analysis_job(job_id: str, df: pd.DataFrame, min_occurrences: int,
                     jobs: JobStore, store: ResultStore) -> None:
    jobs.mark_running(job_id)
    try:
        result = analyze(df, min_occurrences)
        analysis_id = store.save(result)
    except Exception:
        logger.exception("Job %s failed", job_id)                     # Full details → server log
        jobs.mark_failed(job_id, "Analysis failed; see server logs")  # Safe message → client
        return
    jobs.mark_done(job_id, analysis_id)
    logger.info("Job %s done: analysis %s", job_id, analysis_id)