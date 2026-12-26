"""Recovery copies of unsaved work, for the case that the app or the computer stops unexpectedly.

Every running instance owns a folder that is locked while it runs, with a PDF and a small JSON file per
document. A folder whose lock is free belongs to an instance that did not close normally; its copies are
offered at the next start. The copies are written exactly as the document is encrypted.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QLockFile, QStandardPaths

from ..i18n import tr
from .document import PdfError, write_file

_KEEP_FREE = 50 * 1024 * 1024  # bytes; recovery copies never fill up the disk
_NEW = 60  # seconds in which a folder without copies may belong to an instance that is just making it


def folder() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    return Path(base) / "recovery"


def file_stamp(path: str | None) -> list | None:
    """What tells whether a file was changed since: its size and time."""
    try:
        info = os.stat(path) if path else None
        return [info.st_size, info.st_mtime_ns] if info else None
    except OSError:
        return None


def _lock(path: Path) -> QLockFile | None:
    lock = QLockFile(str(path / "lock"))
    lock.setStaleLockTime(0)  # never by age: only when the process that made it is gone
    return lock if lock.tryLock(0) else None


@dataclass
class Copy:
    """A recovery copy left behind by an instance that did not close normally."""
    data_file: Path
    path: str | None  # the document it belongs to
    saved_at: float  # seconds since the epoch
    original: list | None  # `file_stamp` of the document when it was opened or last saved

    @property
    def name(self) -> str:
        return os.path.basename(self.path) if self.path else ""

    def original_changed(self) -> bool:
        """The document itself was changed (or replaced) after this copy was started."""
        now = file_stamp(self.path)
        return now is not None and now != self.original

    def read(self) -> bytes:
        return self.data_file.read_bytes()

    def discard(self) -> None:
        for f in (self.data_file.with_suffix(".json"), self.data_file):
            f.unlink(missing_ok=True)


class Store:
    """The recovery folder of this instance. Files are written on one background thread, in order."""

    def __init__(self):
        self._dir: Path | None = None  # made with the first copy
        self._own_lock: QLockFile | None = None
        self._found: dict[Path, QLockFile] = {}  # abandoned folders this instance has taken over
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="autosave")
        self._closed = False

    def write(self, key: str, data: bytes, path: str | None, original: list | None) -> Future:
        """Replace the copy `key`. The result of the future raises OSError or PdfError if it failed."""
        return self._writer.submit(self._write, key, data, {"path": path, "original": original})

    def _write(self, key: str, data: bytes, info: dict) -> None:
        while self._dir is None:
            path = folder() / uuid.uuid4().hex
            path.mkdir(parents=True)
            self._own_lock = _lock(path)
            if self._own_lock is not None:
                self._dir = path
        if shutil.disk_usage(self._dir).free < len(data) + _KEEP_FREE:
            raise PdfError(tr("There is not enough free disk space."))
        write_file(str(self._dir / f"{key}.pdf"), data)
        info["saved_at"] = time.time()
        write_file(str(self._dir / f"{key}.json"), json.dumps(info).encode())

    def remove(self, key: str) -> None:
        """Forget the copy `key`: the document was saved or closed."""
        if not self._closed:
            self._writer.submit(self._remove, key)

    def _remove(self, key: str) -> None:
        if self._dir is not None:
            for suffix in (".json", ".pdf"):
                (self._dir / (key + suffix)).unlink(missing_ok=True)

    def abandoned(self) -> list[Copy]:
        """Copies left by instances that are gone, newest first. They stay reserved for this instance."""
        copies = []
        try:
            folders = [p for p in folder().iterdir() if p.is_dir()]
        except OSError:
            return []
        for path in folders:
            if path == self._dir or path in self._found:
                continue
            lock = _lock(path)
            if lock is None:  # another instance is running, or has taken it over
                continue
            if not any(path.glob("*.json")) and time.time() - path.stat().st_mtime < _NEW:
                lock.unlock()
                continue
            here = []
            for info in path.glob("*.json"):
                try:
                    meta = json.loads(info.read_text("utf-8"))
                    copy = Copy(info.with_suffix(".pdf"), meta["path"], float(meta["saved_at"]), meta["original"])
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                if copy.data_file.is_file():
                    here.append(copy)
            if here:
                self._found[path] = lock
                copies += here
            else:
                self._delete(path, lock)
        return sorted(copies, key=lambda c: -c.saved_at)

    @staticmethod
    def _delete(path: Path, lock: QLockFile | None) -> None:
        if lock is not None:
            lock.unlock()  # Windows cannot delete a file that is open
        shutil.rmtree(path, ignore_errors=True)

    def close(self) -> None:
        """Normal end: delete this instance's copies. Copies that were found but not dealt with stay."""
        if self._closed:
            return
        self._closed = True
        self._writer.shutdown(wait=True)
        if self._dir is not None:
            self._delete(self._dir, self._own_lock)
        for path, lock in self._found.items():
            if any(path.glob("*.json")):
                lock.unlock()
            else:
                self._delete(path, lock)
