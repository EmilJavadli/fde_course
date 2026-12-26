"""Process every ready file in ./intake_demo/inbox once, then print a summary."""
import logging
from pathlib import Path

from mje_patterns.fingerprints import analyze
from mje_patterns.formats import SAP_PL_FORMAT
from mje_patterns.intake import IntakeFolders, scan_inbox

logging.basicConfig(level="INFO", format="%(levelname)s %(name)s: %(message)s")


def print_coverage(data, path):
    result = analyze(data.df, min_occurrences=2)
    print(f"{path.name}: {result.total_documents} documents, coverage {result.coverage:.0%}")


folders = IntakeFolders(Path("intake_demo"))
for record in scan_inbox(folders, SAP_PL_FORMAT, print_coverage):
    print(f"{record.file_name}: {record.status} - {record.message}")