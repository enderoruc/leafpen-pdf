"""Apply one action to many PDFs, in a separate process.

PyMuPDF is not thread safe and one call can take many seconds (or crash on a damaged file), so
`BatchRun` hands the files to a spawned worker and reads its results through a pipe. Originals are only
read; every result is built in a temporary subfolder of the output folder and then moved into place,
never over something that is already there.
"""
from __future__ import annotations

import multiprocessing
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field

from .. import i18n
from ..i18n import tr
from .convert import EXTENSIONS, ConvertJob, convert
from .document import PERMISSIONS, PdfDocument, PdfError, write_file

ACTIONS = ("compress", "protect", "watermark", "images", "word", "excel")
_TEMP_PREFIX = ".leafpen-batch-"
_MAX_BARREN_DEATHS = 3  # workers in a row that died without reaching a file


@dataclass
class BatchJob:
    files: list[str]
    output_dir: str
    action: str  # one of ACTIONS
    level: str = "medium"  # compress: a key of COMPRESSION_LEVELS
    open_password: str = field(default="", repr=False)  # protect
    owner_password: str = field(default="", repr=False)
    allow: set[str] = field(default_factory=lambda: set(PERMISSIONS))
    text: str = ""  # watermark
    size: float = 60
    angle: float = 45
    opacity: float = 0.3
    color: tuple[float, float, float] = (0.6, 0.6, 0.6)
    behind: bool = False
    fmt: str = "png"  # images: png | jpg
    dpi: int = 150
    per_page: bool = False  # excel: one sheet per page instead of one per table
    language: str = "en"  # of the result messages; a spawned process starts in English
    crash_on: str = field(default="", repr=False)  # tests only: die on this file name ("*": at once)


@dataclass
class FileResult:
    source: str
    status: str  # "ok" | "failed" | "cancelled"
    message: str = ""
    output: str = ""  # the written PDF, or the folder of images
    before: int | None = None  # sizes in bytes, for "compress"
    after: int | None = None


@dataclass
class Event:
    kind: str  # "started" | "finished"
    index: int  # into BatchJob.files
    result: FileResult | None = None  # of a finished file


def _key(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def find_pdfs(folder: str, recursive: bool = False, skip: tuple[str, ...] = ()) -> list[str]:
    """The PDFs in a folder, sorted. Subfolders listed in `skip` (the output folder) are left out."""
    skipped = {_key(p) for p in skip if p}
    found = []
    for root, dirs, names in os.walk(folder):
        found += [os.path.join(root, n) for n in sorted(names, key=str.lower) if n.lower().endswith(".pdf")]
        dirs[:] = sorted((d for d in dirs if recursive and not d.startswith(_TEMP_PREFIX)
                          and _key(os.path.join(root, d)) not in skipped), key=str.lower)
    return found


def check_output_dir(files: list[str], output_dir: str) -> None:
    """Create the output folder; it must not hold any source file. Raises PdfError."""
    if not output_dir or not os.path.isabs(output_dir):
        raise PdfError(tr("Choose an output folder."))
    folders = {_key(os.path.dirname(os.path.abspath(f))) for f in files}
    folders |= {os.path.dirname(_key(f)) for f in files}  # a link's target folder too
    if _key(output_dir) in folders:
        raise PdfError(tr("Choose an output folder that does not contain any of the source files."))
    try:
        os.makedirs(output_dir, exist_ok=True)
    except OSError as e:
        raise PdfError(tr("Could not create the output folder: {error}", error=e.strerror or e)) from e


def _move_new(src: str, folder: str, stem: str, ext: str) -> str:
    """Move a finished file or folder into `folder` as "stem.ext", "stem (2).ext", ..."""
    number = 1
    while True:
        target = os.path.join(folder, f"{stem}{ext}" if number == 1 else f"{stem} ({number}){ext}")
        number += 1
        if os.path.lexists(target):
            continue
        for attempt in range(20):  # antivirus and the indexer briefly lock fresh files on Windows
            try:
                os.rename(src, target)  # unlike os.replace, fails on Windows if the target appeared meanwhile
                return target
            except FileExistsError:
                break
            except PermissionError as e:
                if attempt == 19:
                    raise PdfError(tr("Could not write the file; another program may be using it.")) from e
                time.sleep(0.1)


def _apply(job: BatchJob, doc: PdfDocument, data: bytes, source: str, work: str) -> FileResult:
    stem = os.path.splitext(os.path.basename(source))[0].rstrip(" .") or "document"
    pages = list(range(doc.page_count))
    result = FileResult(source, "ok")
    if job.action == "images":
        folder = os.path.join(work, "images")
        os.mkdir(folder)
        count = len(doc.export_images(pages, os.path.join(folder, stem), job.fmt, job.dpi))
        result.output = _move_new(folder, job.output_dir, stem, "")
        result.message = tr("{count} image(s)", count=count)
        return result

    if job.action in EXTENSIONS:
        return _convert(job, doc, data, result, stem, work)

    signed = doc.has_signatures()
    temp = os.path.join(work, "result.pdf")
    if job.action == "compress":
        out = doc.compressed_bytes(job.level)
        if len(out) >= len(data):
            out, signed = data, False  # an untouched copy keeps its signatures
            result.message = tr("Already small; the file was copied unchanged.")
        result.before, result.after = len(data), len(out)
        write_file(temp, out)
    elif job.action == "protect":
        write_file(temp, doc.protected_bytes(job.open_password, job.allow, job.owner_password))
    elif job.action == "watermark":
        doc.add_watermark(pages, job.text, job.size, job.color, job.opacity, job.angle, job.behind)
        doc.save(temp)
    else:
        raise ValueError(job.action)
    if signed:
        note = tr("The digital signatures are not valid in the new copy.")
        result.message = f"{result.message} {note}".strip()
    result.output = _move_new(temp, job.output_dir, stem, ".pdf")
    return result


def _convert(job: BatchJob, doc: PdfDocument, data: bytes, result: FileResult, stem: str, work: str) -> FileResult:
    if not doc.can_copy:
        raise PdfError(tr("The permissions of this PDF do not allow copying its text, so it cannot be converted."))
    made = convert(data, doc.password, ConvertJob(job.action, list(range(doc.page_count)), job.per_page, job.language))
    if made.data is None:
        raise PdfError(tr("No table was found in this PDF."))
    notes = []
    if made.tables:
        notes.append(tr("{count} table(s)", count=made.tables))
    if len(made.scanned) == doc.page_count:
        notes.append(tr("This is a scan: its text cannot be edited."))
    elif made.scanned:
        notes.append(tr("{count} scanned page(s) cannot be edited.", count=len(made.scanned)))
    if made.unapplied:
        notes.append(tr("Areas marked for redaction were not applied: their content is in the new file."))
    result.message = " ".join(notes)
    temp = os.path.join(work, "result" + EXTENSIONS[job.action])
    write_file(temp, made.data)
    result.output = _move_new(temp, job.output_dir, stem, EXTENSIONS[job.action])
    return result


def process_file(job: BatchJob, source: str, temp_dir: str) -> FileResult:
    """One file of a job. Never raises for a bad file: the result says what went wrong."""
    try:
        with open(source, "rb") as f:
            data = f.read()
    except OSError as e:
        return FileResult(source, "failed", tr("Could not read the file: {error}", error=e.strerror or e))
    doc = None
    try:
        doc = PdfDocument(data)
        work = tempfile.mkdtemp(dir=temp_dir)
        try:
            return _apply(job, doc, data, source, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    except PdfError as e:
        message = str(e)
    except OSError as e:
        message = tr("Could not write the result: {error}", error=e.strerror or e)
    except Exception as e:  # MuPDF raises many types; one bad file must not stop the rest
        message = tr("Could not process the file: {error}", error=e)
    finally:
        if doc is not None:
            doc.close()
    return FileResult(source, "failed", message)


def _worker(job: BatchJob, indexes: list[int], temp_dir: str, conn) -> None:
    i18n.set_language(job.language)
    if job.crash_on == "*":
        os._exit(3)
    try:
        for index in indexes:
            conn.send(("started", index, None))
            if os.path.basename(job.files[index]) == job.crash_on:
                os._exit(3)
            conn.send(("finished", index, process_file(job, job.files[index], temp_dir)))
    except (BrokenPipeError, KeyboardInterrupt):
        pass  # the app is gone


class BatchRun:
    """A job running in one worker process. Call `poll()` regularly until `finished`."""

    def __init__(self, job: BatchJob):
        self.job = job
        self.finished = False
        self.results: list[FileResult | None] = [None] * len(job.files)
        self._pending = list(range(len(job.files)))
        self._current: int | None = None
        self._events: list[Event] = []
        self._process = None
        self._conn = None
        self._temp = ""
        self._barren = 0

    def start(self) -> None:
        """Check the output folder and start the worker. Raises PdfError."""
        check_output_dir(self.job.files, self.job.output_dir)
        try:
            self._temp = tempfile.mkdtemp(prefix=_TEMP_PREFIX, dir=self.job.output_dir)
        except OSError as e:
            raise PdfError(tr("Could not write to the output folder: {error}", error=e.strerror or e)) from e
        try:
            self._spawn()
        except OSError as e:
            self._finish()
            raise PdfError(tr("The background process could not be started.")) from e

    def poll(self) -> list[Event]:
        """What happened since the last call. Does not block while files are being processed."""
        if self._process is not None:
            dead = not self._process.is_alive()  # asked before reading, so nothing it sent is missed
            self._receive()
            if not self._pending:
                self._finish()
            elif dead:
                self._worker_died()
        events, self._events = self._events, []
        return events

    def cancel(self) -> None:
        """Stop at once; finished files stay. The next `poll()` reports the rest as cancelled."""
        if self.finished:
            return
        self._stop_worker(wait=0)
        for index in list(self._pending):
            self._done(index, FileResult(self.job.files[index], "cancelled"))
        self._finish()

    def close(self) -> None:
        self.cancel()

    def _spawn(self) -> None:
        context = multiprocessing.get_context("spawn")
        self._conn, child = context.Pipe(duplex=False)
        try:
            self._process = context.Process(target=_worker, daemon=True,
                                            args=(self.job, list(self._pending), self._temp, child))
            self._process.start()
        except OSError:
            self._process = None
            raise
        finally:
            child.close()  # so a dead worker shows as the end of the pipe

    def _receive(self) -> None:
        try:
            while self._conn.poll():
                kind, index, result = self._conn.recv()
                if kind == "started":
                    self._current, self._barren = index, 0
                    self._events.append(Event("started", index))
                else:
                    self._done(index, result)
        except (EOFError, OSError):
            pass

    def _done(self, index: int, result: FileResult) -> None:
        self.results[index] = result
        self._pending.remove(index)
        if self._current == index:
            self._current = None
        self._events.append(Event("finished", index, result))

    def _worker_died(self) -> None:
        self._stop_worker(wait=0)
        if self._current is not None:
            message = tr("Processing stopped unexpectedly on this file.")
            self._done(self._current, FileResult(self.job.files[self._current], "failed", message))
        else:
            self._barren += 1
        if self._pending and self._barren < _MAX_BARREN_DEATHS:
            try:
                self._spawn()
                return
            except OSError:
                pass
        for index in list(self._pending):
            self._done(index, FileResult(self.job.files[index], "failed",
                                         tr("The background process could not be started.")))
        self._finish()

    def _stop_worker(self, wait: float) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.join(wait)
        if process.is_alive():
            process.terminate()
            process.join(5)
        self._receive()  # whatever it finished before it stopped
        self._conn.close()

    def _finish(self) -> None:
        self._stop_worker(wait=5)
        if self._temp:
            for _ in range(10):  # a scanner may still hold a file of a stopped worker
                shutil.rmtree(self._temp, ignore_errors=True)
                if not os.path.exists(self._temp):
                    break
                time.sleep(0.1)
        self.finished = True
