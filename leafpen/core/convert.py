"""PDF to Word and PDF to Excel, in a separate process.

Reading the layout of a long document takes a while and PyMuPDF is not thread safe, so `ConvertRun` hands the bytes
of the document to a spawned worker, as `batch` does, and gets the finished file back through a pipe. Nothing is
written to disk on the way: the document may be protected with a password.
"""
from __future__ import annotations

import multiprocessing
import os
import threading
from dataclasses import dataclass, field

from .. import i18n
from ..i18n import tr
from .document import PdfError

EXTENSIONS = {"word": ".docx", "excel": ".xlsx", "lines": ".xlsx"}


@dataclass
class ConvertJob:
    kind: str  # "word" | "excel" | "lines": an Excel sheet with the text line by line
    pages: list[int]
    per_page: bool = False  # Excel: one sheet per page instead of one per table
    language: str = "en"  # of messages and sheet names, and how unclear numbers are read
    crash: bool = field(default=False, repr=False)  # tests only: the worker dies


@dataclass
class Converted:
    data: bytes | None  # the finished file; None if there was nothing to write
    tables: int = 0
    scanned: list[int] = field(default_factory=list)  # pages that are only a picture
    unapplied: bool = False  # there are redaction marks that were never applied


def convert(data: bytes, password: str | None, job: ConvertJob, progress=None) -> Converted:
    """Do the work here and now. The language must be set already."""
    from . import layout, pageread, to_excel, to_word  # only the worker needs them

    source = pageread.Source(data, password)
    turkish = job.language == "tr"
    try:
        if job.kind == "lines":
            return Converted(to_excel.write_lines(source, job.pages, turkish, tr("Text"), progress))
        result = layout.read(source, job.pages, progress)
        out = Converted(None, scanned=[f.number for f in result.pages if f.scanned or f.recognized],
                        unapplied=result.unapplied)
        if job.kind == "word":
            out.data = to_word.write(result)
        else:
            out.data, out.tables = to_excel.write(result, job.per_page, turkish, tr("Page {number}"), tr("Table {number}"))
        return out
    finally:
        source.close()


def _worker(job: ConvertJob, password: str | None, inbox, outbox) -> None:
    i18n.set_language(job.language)
    try:
        data = inbox.recv_bytes()
        if job.crash:
            os._exit(3)
        try:
            result = convert(data, password, job, lambda done, total: outbox.send(("progress", done, total)))
            outbox.send(("done", result, None))
        except PdfError as e:
            outbox.send(("failed", str(e), None))
        except MemoryError:
            outbox.send(("failed", tr("There is not enough memory for this document."), None))
        except Exception as e:  # MuPDF raises many types
            outbox.send(("failed", tr("Could not convert the document: {error}", error=e), None))
    except (EOFError, OSError, KeyboardInterrupt):
        pass  # the app is gone or cancelled


class ConvertRun:
    """One conversion. Call `poll()` regularly until `finished`; then look at `result` and `error`."""

    def __init__(self, data: bytes, password: str | None, job: ConvertJob):
        self.job = job
        self.done, self.total = 0, len(job.pages)
        self.finished = self.cancelled = False
        self.result: Converted | None = None
        self.error = ""
        self._data, self._password = data, password
        self._process = self._inbox = None

    def start(self) -> None:
        """Raises PdfError if no process can be started."""
        context = multiprocessing.get_context("spawn")
        self._inbox, outbox = context.Pipe(duplex=False)
        reader, sender = context.Pipe(duplex=False)
        try:
            process = context.Process(target=_worker, daemon=True, args=(self.job, self._password, reader, outbox))
            process.start()
        except OSError as e:
            self._inbox.close()
            sender.close()
            self.finished = True
            raise PdfError(tr("The background process could not be started.")) from e
        finally:
            reader.close()
            outbox.close()  # so a dead worker shows as the end of the pipe
        self._process = process
        data, self._data = self._data, b""

        def send() -> None:  # waits until the worker reads, which takes a moment to start
            try:
                sender.send_bytes(data)
            except (OSError, ValueError):
                pass  # it died or was cancelled
            finally:
                sender.close()

        threading.Thread(target=send, daemon=True).start()

    def poll(self) -> None:
        """Take in what the worker reported. Does not block while it is working."""
        if self.finished:
            return
        dead = not self._process.is_alive()  # asked before reading, so nothing it sent is missed
        try:
            while not self.finished and self._inbox.poll():
                kind, what, total = self._inbox.recv()
                if kind == "progress":
                    self.done, self.total = what, total
                elif kind == "done":
                    self.result = what
                    self._stop(wait=5)
                else:
                    self.error = what
                    self._stop(wait=5)
        except (EOFError, OSError):
            dead = True
        if dead and not self.finished:
            self.error = tr("The conversion stopped unexpectedly.")
            self._stop(wait=1)

    def cancel(self) -> None:
        if not self.finished:
            self.cancelled = True
            self._stop(wait=0)

    def _stop(self, wait: float) -> None:
        self.finished = True
        if self._process is not None:
            self._process.join(wait)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(5)
            self._inbox.close()
