"""Posting-fingerprint analysis for manual journal entries."""
import logging

import pandas as pd

from mje_patterns.models import CoverageResult

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = {"doc_id", "gl_account"}


def validate_journal_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Check columns once at the boundary; drop unusable lines with a warning."""
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {sorted(missing)}")

    empty_gl = df["gl_account"].isna()
    if empty_gl.any():
        logger.warning("Skipping %d lines with an empty GL account", int(empty_gl.sum()))
    return df.loc[~empty_gl]


def build_fingerprints(df: pd.DataFrame) -> pd.Series:
    """Return one fingerprint per document: its sorted, unique GL accounts."""
    return (
        df.groupby("doc_id")["gl_account"]
        .apply(lambda s: "|".join(sorted(s.astype(str).unique())))
        .rename("fingerprint")
    )


def analyze(df: pd.DataFrame, min_occurrences: int) -> CoverageResult:
    """Validate input, build fingerprints, and return a typed result."""
    clean = validate_journal_frame(df)
    fingerprints = build_fingerprints(clean)
    logger.info("Built fingerprints for %d documents", len(fingerprints))

    counts = fingerprints.value_counts()
    recurring = counts[counts >= min_occurrences].index
    recurring_docs = int(fingerprints.isin(recurring).sum())
    logger.debug("Recurring fingerprints: %s", list(recurring))

    total = len(fingerprints)
    return CoverageResult(
        total_documents=total,
        recurring_documents=recurring_docs,
        coverage=recurring_docs / total if total else 0.0,
        min_occurrences=min_occurrences,
    )