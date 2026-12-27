"""Converting in a separate process, and the dialogs around it."""
import os
import time

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QSettings, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox  # noqa: E402

from leafpen import i18n  # noqa: E402
from leafpen.core import batch, office  # noqa: E402
from leafpen.core.convert import Converted, ConvertJob, ConvertRun  # noqa: E402
from leafpen.core.document import PdfDocument, PdfError  # noqa: E402
from leafpen.ui import convert, main_window  # noqa: E402

from .conftest import make_pdf  # noqa: E402
from .test_to_excel import cells  # noqa: E402
from .test_to_word import paragraphs, table_doc  # noqa: E402

ROWS = [["Ad", "Adet", "Tutar"], ["Gül", "3", "45,00"], ["Lale", "5", "60,00"]]


def finish(run):
    run.start()
    end = time.monotonic() + 40
    while not run.finished:
        assert time.monotonic() < end
        run.poll()
        time.sleep(0.02)
    return run


def protected(**kwargs):
    doc = pymupdf.open("pdf", make_pdf())
    return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="sahip", **kwargs)


def test_worker_process():
    run = finish(ConvertRun(protected(user_pw="gizli"), "gizli", ConvertJob("word", [0])))
    assert not run.error and run.done == 1
    assert "Birinci satır" in " ".join(paragraphs(run.result.data))


def test_worker_that_dies_and_bad_input():
    assert "unexpectedly" in finish(ConvertRun(make_pdf(), None, ConvertJob("word", [0], crash=True))).error
    run = finish(ConvertRun(b"not a pdf", None, ConvertJob("word", [0])))
    assert "Could not convert" in run.error and run.result is None


def test_cancel_stops_the_worker():
    run = ConvertRun(make_pdf(pages=30), None, ConvertJob("word", list(range(30))))
    run.start()
    process = run._process
    run.cancel()
    assert run.finished and run.cancelled and not process.is_alive()


# ---- batch -----------------------------------------------------------------------

def one(tmp_path, data, action, **kwargs):
    source = tmp_path / "belge.pdf"
    source.write_bytes(data)
    out, temp = tmp_path / "out", tmp_path / "temp"
    out.mkdir(exist_ok=True)
    temp.mkdir(exist_ok=True)
    return batch.process_file(batch.BatchJob([str(source)], str(out), action, **kwargs), str(source), str(temp))


def test_batch_actions(tmp_path):
    result = one(tmp_path, table_doc(ROWS).tobytes(), "word")
    assert result.status == "ok" and result.output.endswith("belge.docx") and os.path.getsize(result.output)
    result = one(tmp_path, table_doc(ROWS).tobytes(), "excel", per_page=True)
    assert result.status == "ok" and result.output.endswith("belge.xlsx") and "1 table" in result.message
    result = one(tmp_path, make_pdf(), "excel")
    assert result.status == "failed" and "No table" in result.message
    result = one(tmp_path, protected(permissions=pymupdf.PDF_PERM_PRINT), "word")
    assert result.status == "failed" and "permissions" in result.message


# ---- the window -------------------------------------------------------------------

@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    i18n.set_language("en")
    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(main_window, "QSettings", lambda *_a: QSettings(ini, QSettings.Format.IniFormat))
    monkeypatch.setattr(main_window.MainWindow, "_follow_moved_folder", lambda self: None)
    style, palette, sheet = app.style().objectName(), app.palette(), app.styleSheet()
    w = main_window.MainWindow()
    w.said, w.opened, w.answer = [], [], QMessageBox.StandardButton.No

    def say(_parent, _title, text, *_args):
        w.said.append(text)
        return w.answer

    for name in ("question", "information", "warning"):
        monkeypatch.setattr(QMessageBox, name, say)
    monkeypatch.setattr(convert, "open_file", w.opened.append)
    monkeypatch.setattr(convert.ConvertDialog, "exec", lambda self: True)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda _p, _t, name, _f: (str(tmp_path / os.path.basename(name)), ""))
    w.show()
    yield w
    w._confirm_discard = lambda: True
    w.close()
    w.deleteLater()
    app.setStyle(style)
    app.setPalette(palette)
    app.setStyleSheet(sheet)
    i18n.set_language("en")


def show(window, tmp_path, data):
    path = tmp_path / "belge.pdf"
    path.write_bytes(data)
    assert window.open_path(str(path))


def test_word_includes_unsaved_changes(window, tmp_path):
    show(window, tmp_path, make_pdf(pages=2))
    window.doc.delete_pages([1])
    window.doc.add_watermark([0], "TASLAK", 40, (0.5, 0.5, 0.5), 1.0, 0, False)
    window.answer = QMessageBox.StandardButton.Yes
    window.act_to_word.trigger()
    data = (tmp_path / "belge.docx").read_bytes()
    assert "Birinci satır" in " ".join(paragraphs(data)) and b"TASLAK" in _all(data)
    assert "saved" in window.said[-1] and window.opened == [str(tmp_path / "belge.docx")]
    assert window.doc.dirty


def _all(data):
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return b"".join(z.read(n) for n in z.namelist())


def test_excel_and_the_offer_without_a_table(window, tmp_path):
    show(window, tmp_path, table_doc(ROWS).tobytes())
    window.act_to_excel.trigger()
    assert cells((tmp_path / "belge.xlsx").read_bytes())["A2"] == "Gül"
    os.remove(tmp_path / "belge.xlsx")
    show(window, tmp_path, make_pdf())
    window.act_to_excel.trigger()
    assert "No table" in window.said[-1] and not (tmp_path / "belge.xlsx").exists()
    window.answer = QMessageBox.StandardButton.Yes
    window.act_to_excel.trigger()
    assert "Birinci satır ğüşıöç" in cells((tmp_path / "belge.xlsx").read_bytes()).values()


def test_a_pdf_that_forbids_copying_is_not_converted(window, tmp_path):
    show(window, tmp_path, protected(permissions=pymupdf.PDF_PERM_PRINT))
    window.act_to_word.trigger()
    assert "permissions" in window.said[-1] and not (tmp_path / "belge.docx").exists()


def test_page_choice(window, tmp_path):
    show(window, tmp_path, make_pdf(pages=9))
    dialog = convert.ConvertDialog(window, "word", window._page_scope(), 9)
    assert dialog.pages() == list(range(9))
    dialog.scope.setCurrentIndex(dialog.scope.count() - 1)
    dialog.range.setText("2-3, 8-, 3")
    assert dialog.pages() == [1, 2, 7, 8]
    dialog.range.setText("12")
    with pytest.raises(PdfError):
        dialog.pages()


def test_scanned_pages_are_told():
    text = convert.notes(Converted(b"", scanned=[0, 1]), "word", 2)[0]
    assert "cannot be edited" in text and "2" not in text
    assert "Scanned pages: 2." in convert.notes(Converted(b"", scanned=[1]), "word", 2)[0]


class FakeRun:
    """Stands in for OfficeRun."""
    results: list = []

    def __init__(self, path, password=None):
        self.path, self.password = path, password
        self.finished = self.cancelled = self.needs_password = False
        self.data, self.error = None, ""

    def start(self):
        FakeRun.started.append((os.path.basename(self.path), self.password))

    def poll(self):
        self.finished = True
        if self.password is None and "locked" in self.path:
            self.needs_password, self.error = True, "protected"
        elif "bad" in self.path:
            self.error = "damaged"
        else:
            self.data = make_pdf()

    def cancel(self):
        self.cancelled = self.cancelled or not self.finished


@pytest.fixture
def fake_office(monkeypatch):
    FakeRun.started = []
    monkeypatch.setattr(office, "converter", lambda kind: "office")
    monkeypatch.setattr(office, "OfficeRun", FakeRun)
    return FakeRun


def test_office_files_open_as_unsaved_tabs(window, tmp_path, fake_office, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a: ("gizli", True))
    convert.office_to_pdf(window, ["c:/x/Teklif.docx", "c:/x/bad.xlsx", "c:/x/locked.pptx"])
    assert fake_office.started == [("Teklif.docx", None), ("bad.xlsx", None), ("locked.pptx", None), ("locked.pptx", "gizli")]
    assert [t.name for t in window.tabs.tabs()] == ["Teklif.pdf", "locked.pdf"]
    assert window.doc.path is None and window.doc.dirty
    assert "bad.xlsx" in window.said[-1] and "damaged" in window.said[-1]


def test_dropped_office_files_are_converted(window, fake_office):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("c:/x/Teklif.docx"), QUrl.fromLocalFile("c:/x/~$Teklif.docx")])
    window.dropEvent(QDropEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier))
    assert fake_office.started == []  # not while Explorer waits
    for _ in range(100):
        QApplication.processEvents()
        time.sleep(0.01)
        if len(window.tabs.tabs()):
            break
    assert fake_office.started == [("Teklif.docx", None)]


def test_no_office_is_explained_before_choosing(window, monkeypatch):
    monkeypatch.setattr(office, "converter", lambda kind: None)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_a: pytest.fail("asked for a file"))
    window._start_action("office")
    assert "LibreOffice" in window.said[-1]


def test_cancel_in_the_progress_dialog(window):
    run = FakeRun("x")
    run.poll = lambda: None
    dialog = convert.ProgressDialog(window, run, "…")
    dialog.reject()
    assert run.cancelled
