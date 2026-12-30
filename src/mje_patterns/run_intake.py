"""Local demo: process every ready file in ./data/intake/inbox once, using the local database."""
import logging
from pathlib import Path

from mje_patterns.db import create_tables, make_engine
from mje_patterns.file_storage import LocalFileStorage
from mje_patterns.fingerprints import analyze
from mje_patterns.formats import SAP_PL_FORMAT
from mje_patterns.intake import scan_inbox
from mje_patterns.intake_store import SqlIntakeStore

logging.basicConfig(level="INFO", format="%(levelname)s %(name)s: %(message)s")

Path("data").mkdir(exist_ok=True)
engine = make_engine("sqlite:///data/mje.db")
create_tables(engine)
storage = LocalFileStorage(Path("data/intake"))


def print_coverage(data, file_name, sha256):
    result = analyze(data.df, min_occurrences=2)
    print(f"{file_name}: {result.total_documents} documents, coverage {result.coverage:.0%}")


for record in scan_inbox(storage, SqlIntakeStore(engine), SAP_PL_FORMAT, print_coverage):
    print(f"{record.file_name}: {record.status} - {record.message}")
engine.dispose()