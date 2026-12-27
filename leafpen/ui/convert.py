"""PDF to Word and Excel, and Office files to PDF: the dialogs around `core.convert` and `core.office`."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QProgressBar, QVBoxLayout)

from .. import APP_NAME, i18n
from ..core import office
from ..core.convert import EXTENSIONS, Converted, ConvertJob, ConvertRun
from ..core.document import PdfDocument, PdfError, write_file
from ..core.pdftools import parse_ranges
from ..i18n import tr
from . import theme
from .dialogs import PageScope, _buttons, warn
from .tabs import DocTab


class ConvertDialog(QDialog):
    """Which pages, and for Excel how they are spread over sheets."""

    def __init__(self, parent, kind: str, scope: PageScope, page_count: int):
        super().__init__(parent)
        word = kind == "word"
        self.setWindowTitle(tr("PDF to Word") if word else tr("PDF to Excel"))
        self._count = page_count
        self.scope = scope
        self.scope.addItem(tr("Page range"), None)
        self.range = QLineEdit()
        self.range.setPlaceholderText("1-3, 5, 8-")
        self.range.setAccessibleName(tr("Page range"))
        self.sheets = QComboBox()
        self.sheets.addItem(tr("One sheet for each table"), False)
        self.sheets.addItem(tr("One sheet for each page"), True)
        hint = QLabel(tr("Text, headings, lists, tables and pictures become a document you can edit. Pages with a "
                         "complicated design may look a little different.") if word else
                      tr("The tables on the pages are found and become sheets. Amounts and dates become real numbers "
                         "and dates you can calculate with."))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {theme.current().muted};")
        form = QFormLayout(self)
        form.addRow(tr("Pages:"), self.scope)
        form.addRow("", self.range)
        if not word:
            form.addRow(tr("Sheets:"), self.sheets)
        form.addRow(hint)
        form.addRow(_buttons(self, tr("Convert…")))
        self._form = form
        self.scope.currentIndexChanged.connect(lambda _i: self._show_range())
        self._show_range()
        self.resize(440, 200)

    def _show_range(self):
        custom = self.scope.pages() is None
        self._form.setRowVisible(self.range, custom)
        if custom:
            self.range.setFocus()

    def pages(self) -> list[int]:
        """Raises PdfError for a range that makes no sense."""
        pages = self.scope.pages()
        if pages is None:
            pages = sorted({p for group in parse_ranges(self.range.text(), self._count) for p in group})
        return pages

    def accept(self):
        try:
            self.pages()
        except PdfError as e:
            warn(self, str(e))
            self.range.setFocus()
            return
        super().accept()


class ProgressDialog(QDialog):
    """Shows a running `ConvertRun` or `OfficeRun` until it has finished; closing the dialog cancels it."""

    def __init__(self, parent, run, text: str):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self._run = run
        self.label = QLabel(text)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.bar.setAccessibleName(tr("Progress"))
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        for widget in (self.label, self.bar, self.buttons):
            lay.addWidget(widget)
        self.setMinimumWidth(380)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(60)

    def _poll(self):
        self._run.poll()
        done, total = getattr(self._run, "done", 0), getattr(self._run, "total", 0)
        if total > 1 and 0 < done < total:
            self.bar.setRange(0, total)
            self.bar.setValue(done)
        elif done:
            self.bar.setRange(0, 0)  # the pages are read; now the file is put together
        if self._run.finished:
            self._timer.stop()
            self.accept()

    def reject(self):
        self._timer.stop()
        self._run.cancel()
        super().reject()


def _wait(window, run, text: str) -> bool:
    """Start a run and show it until it ends. False after Cancel."""
    run.start()
    if not run.finished:
        dialog = ProgressDialog(window, run, text)
        dialog.exec()
        dialog.deleteLater()
        run.cancel()  # does nothing if it has finished
    return not run.cancelled


# ---- PDF to Word and Excel -------------------------------------------------------------------------------------

def pdf_to(window, kind: str) -> None:
    """Convert the open document, with its unsaved changes; `kind` is "word" or "excel"."""
    doc = window.doc
    if not doc.can_copy:
        warn(window, tr("The permissions of this PDF do not allow copying its text, so it cannot be converted."))
        return
    window.view.finish_inline(commit=True)
    if not window._confirm_pending_redactions():
        return
    dialog = ConvertDialog(window, kind, window._page_scope(), doc.page_count)
    if not dialog.exec():
        return
    job = ConvertJob(kind, dialog.pages(), dialog.sheets.currentData(), i18n.language())
    title = tr("Save as Word document") if kind == "word" else tr("Save as Excel workbook")
    name = tr("Word documents (*.docx)") if kind == "word" else tr("Excel workbooks (*.xlsx)")
    path = window._save_copy_path(title, window._base_name() + EXTENSIONS[kind], name)
    if not path:
        return
    if not path.lower().endswith(EXTENSIONS[kind]):
        path += EXTENSIONS[kind]
        if os.path.exists(path):  # Windows asked about the name without the ending
            warn(window, tr("This file already exists:\n{path}", path=path))
            return
    result = _convert(window, doc, job)
    if result is not None and result.data is None and kind == "excel":
        if QMessageBox.question(window, APP_NAME, _no_table(result, job) + "\n\n" + tr(
                "Do you want the text line by line in Excel instead?")) != QMessageBox.StandardButton.Yes:
            return
        job.kind = "lines"
        result = _convert(window, doc, job)
        if result is not None and result.data is None:
            QMessageBox.information(window, APP_NAME, tr("There is no text on these pages."))
            return
    if result is None:
        return
    try:
        write_file(path, result.data)
    except PdfError as e:
        warn(window, str(e))
        return
    except OSError as e:
        warn(window, tr("Could not save: {error}", error=e))
        return
    window.settings.setValue("last_dir", os.path.dirname(path))
    _offer(window, path, result, job)


def _convert(window, doc, job: ConvertJob) -> Converted | None:
    """None after an error, which has been shown, or Cancel."""
    run = ConvertRun(doc.recovery_bytes(), doc.password, job)
    try:
        if not _wait(window, run, tr("Converting {count} page(s)…", count=len(job.pages))):
            return None
    except PdfError as e:
        warn(window, str(e))
        return None
    if run.error:
        warn(window, run.error)
        return None
    return run.result


def _no_table(result: Converted, job: ConvertJob) -> str:
    if len(result.scanned) == len(job.pages):
        return tr("These pages are scans, that is pictures without text, so no table can be read from them.")
    return tr("No table was found on these pages.")


def notes(result: Converted, kind: str, total: int) -> list[str]:
    """What the user should know about the finished file."""
    out = []
    pages = ", ".join(str(p + 1) for p in result.scanned[:12]) + ("…" if len(result.scanned) > 12 else "")
    if result.scanned and kind == "word":
        if len(result.scanned) == total:
            out.append(tr("This PDF is a scan: its pages are pictures without text. They were put into the document as "
                          "pictures, and the text in them cannot be edited."))
        else:
            out.append(tr("Scanned pages: {pages}. They were put into the document as pictures, and the text in them "
                          "cannot be edited.", pages=pages))
    elif result.scanned:
        out.append(tr("Scanned pages: {pages}. They are pictures without text and were left out.", pages=pages))
    if result.unapplied:
        out.append(tr("Areas marked for redaction were not applied: their content is in the new file."))
    return out


def _offer(window, path: str, result: Converted, job: ConvertJob) -> None:
    if job.kind == "word":
        text = tr("Word document saved:\n{path}", path=path)
    elif result.tables:
        text = tr("Excel workbook with {count} table(s) saved:\n{path}", count=result.tables, path=path)
    else:
        text = tr("Excel workbook saved:\n{path}", path=path)
    text = "\n\n".join([text, *notes(result, job.kind, len(job.pages)), tr("Open it now?")])
    if QMessageBox.question(window, APP_NAME, text) == QMessageBox.StandardButton.Yes:
        open_file(path)


def open_file(path: str) -> None:
    """In the program Windows uses for it."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


# ---- Office to PDF ---------------------------------------------------------------------------------------------

def office_files(paths: list[str]) -> list[str]:
    return [p for p in paths if office.kind_of(p) and not os.path.basename(p).startswith("~$")]  # ~$: Office's lock


def office_to_pdf(window, paths: list[str] | None = None) -> None:
    """Convert Word, Excel and PowerPoint files; each result opens as a new, unsaved document."""
    if not any(office.converter(kind) for kind in office.KINDS):  # say so before a file has to be chosen
        QMessageBox.information(window, APP_NAME, office.no_program_text())
        return
    if paths is None:
        patterns = " ".join("*" + ext for ext in office.EXTENSIONS)
        paths, _ = QFileDialog.getOpenFileNames(window, tr("Office files to PDF"), window._last_dir(),
                                                tr("Word, Excel and PowerPoint files ({patterns})", patterns=patterns))
    for path in paths:
        if not _office_file(window, path):
            break


def _office_file(window, path: str) -> bool:
    """One file. False after Cancel, which stops the rest too."""
    name = os.path.basename(path)
    password = None
    while True:
        run = office.OfficeRun(path, password)
        try:
            if not _wait(window, run, tr("Converting to PDF: {name}", name=name)):
                return False
        except PdfError as e:
            warn(window, f"{name}\n\n{e}")
            return True
        if not run.needs_password:
            break
        password, ok = QInputDialog.getText(
            window, tr("Password"), f"{name}\n\n{run.error} " + tr("Enter the password:"), QLineEdit.EchoMode.Password)
        if not ok:
            return False
    if run.error:
        warn(window, f"{name}\n\n{run.error}")
        return True
    try:
        doc = PdfDocument(run.data)
    except PdfError as e:
        warn(window, f"{name}\n\n{e}")
        return True
    doc.mark_recovered(None)  # it is in no file yet, so closing asks about saving
    window.settings.setValue("last_dir", os.path.dirname(os.path.abspath(path)))
    window.tabs.add(DocTab(doc, title=Path(path).stem + ".pdf"))
    window.statusBar().showMessage(tr("Converted: {name}. Save it to keep the PDF.", name=name), 8000)
    return True
