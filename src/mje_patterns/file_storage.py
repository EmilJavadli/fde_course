"""Where intake files live: a local folder (dev and tests) or Azure Blob Storage (cloud).

Files are addressed by names like "inbox/journals.csv" in both backends.
"""
import os
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Protocol

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import ContainerClient

INBOX = "inbox/"
PROCESSED = "processed/"
FAILED = "failed/"
DUPLICATES = "duplicates/"
MARKER_SUFFIX = ".done"
ALLOWED_SUFFIXES = (".csv", ".xlsx")


class FileStorage(Protocol):
    """What the intake needs from any storage. Missing files raise FileNotFoundError."""

    def list_names(self, prefix: str) -> list[str]: ...
    def size(self, name: str) -> int: ...
    def read(self, name: str) -> bytes: ...
    def write(self, name: str, data: bytes) -> None: ...
    def move(self, name: str, to_prefix: str) -> str | None: ...
    def delete(self, name: str) -> None: ...


def ready_files(storage: FileStorage) -> list:
    """Inbox files the sender has FINISHED writing (their .done marker exists)."""
    names = set(storage.list_names(INBOX))
    return sorted(n for n in names
                  if n.lower().endswith(ALLOWED_SUFFIXES) and n + MARKER_SUFFIX in names)


def candidate_names(name: str, to_prefix: str, limit: int = 1000) -> Iterator:
    """inbox/a.csv -> processed/a.csv, processed/a_1.csv, processed/a_2.csv, ..."""
    path = PurePosixPath(name)
    yield f"{to_prefix}{path.name}"
    for n in range(1, limit):
        yield f"{to_prefix}{path.stem}_{n}{path.suffix}"


# ---------------------------------------------------------------- local folder
class LocalFileStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _path(self, name: str) -> Path:
        if ".." in PurePosixPath(name).parts:
            raise ValueError(f"invalid file name: {name}")
        return self.root / name

    def list_names(self, prefix: str) -> list:
        folder = self._path(prefix)
        if not folder.is_dir():
            return []
        return [prefix + p.name for p in folder.iterdir() if p.is_file()]

    def size(self, name: str) -> int:
        return self._path(name).stat().st_size

    def read(self, name: str) -> bytes:
        return self._path(name).read_bytes()

    def write(self, name: str, data: bytes) -> None:
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:  # "x" = fail if the file already exists
            f.write(data)

    def move(self, name: str, to_prefix: str) -> str | None:
        """Move without overwriting. Returns the new name, or None if the file is already gone."""
        source = self._path(name)
        if not source.exists():
            return None
        self._path(to_prefix).mkdir(parents=True, exist_ok=True)
        for target_name in candidate_names(name, to_prefix):
            target = self._path(target_name)
            if target.exists():
                continue
            try:
                os.replace(source, target)
            except FileNotFoundError:  # another worker moved it first
                return None
            return target_name
        return None

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)


# ---------------------------------------------------------------- Azure Blob Storage
class BlobFileStorage:
    """The same interface on top of one Azure Blob Storage container."""

    def __init__(self, container: ContainerClient) -> None:
        self._container = container

    @classmethod
    def from_connection_string(cls, connection_string: str, container_name: str) -> "BlobFileStorage":
        container = ContainerClient.from_connection_string(connection_string, container_name)
        try:
            container.create_container()
        except ResourceExistsError:
            pass
        return cls(container)

    def list_names(self, prefix: str) -> list:
        return [b.name for b in self._container.list_blobs(name_starts_with=prefix)
                if "/" not in b.name[len(prefix):]]  # direct children only, like a folder

    def size(self, name: str) -> int:
        try:
            return self._container.get_blob_client(name).get_blob_properties().size
        except ResourceNotFoundError:
            raise FileNotFoundError(name) from None

    def read(self, name: str) -> bytes:
        try:
            return self._container.download_blob(name).readall()
        except ResourceNotFoundError:
            raise FileNotFoundError(name) from None

    def write(self, name: str, data: bytes) -> None:
        try:
            self._container.upload_blob(name, data, overwrite=False)
        except ResourceExistsError:
            raise FileExistsError(name) from None

    def move(self, name: str, to_prefix: str) -> str | None:
        """Blob Storage has no 'move': copy to the new name, then delete the original."""
        try:
            data = self.read(name)
        except FileNotFoundError:  # another worker moved it first
            return None
        for target_name in candidate_names(name, to_prefix):
            try:
                self._container.upload_blob(target_name, data, overwrite=False)
            except ResourceExistsError:  # name taken: try the next one
                continue
            self.delete(name)
            return target_name
        return None

    def delete(self, name: str) -> None:
        try:
            self._container.delete_blob(name)
        except ResourceNotFoundError:
            pass