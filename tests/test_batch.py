import os
import time

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from leafpen import i18n  # noqa: E402
from leafpen.core import batch  # noqa: E402
from leafpen.core.batch import BatchJob, BatchRun, find_pdfs, process_file  # noqa: E402
from leafpen.core.document import PdfDocument, PdfError  # noqa: E402
from leafpen.ui.batch import BatchDialog  # noqa: E402

from .conftest import make_pdf  # noqa: E402


@pytest.fixture(autouse=True)
def _english():
    i18n.set_language("en")
    yield
    i18n.set_language("en")


def _write(path, data=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(make_pdf() if data is None else data)
    return str(path)


def _encrypted(password="secret"):
    doc = pymupdf.open("pdf", make_pdf())
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password)
    doc.close()
    return data


def _job(files, out, action="compress", **kwargs):
    return BatchJob([str(f) for f in files], str(out), action, **kwargs)


def _one(tmp_path, source, action, **kwargs):
    """`process_file` in this process, as the worker calls it."""
    out, temp = tmp_path / "out", tmp_path / "temp"
    out.mkdir(exist_ok=True)
    temp.mkdir(exist_ok=True)
    result = process_file(_job([source], out, action, **kwargs), str(source), str(temp))
    assert os.listdir(temp) == []
    return result


def _finish(run, until=None):
    """Poll to the end (or until `until(event)`), returning the events."""
    events = []
    deadline = time.monotonic() + 30
    while not run.finished:
        assert time.monotonic() < deadline, "the run did not finish"
        new = run.poll()
        events += new
        if until and any(until(e) for e in new):
            break
        time.sleep(0.005)
    return events + run.poll()


def _no_temp(folder):
    return not [n for n in os.listdir(folder) if n.startswith(".leafpen-batch-")]


# ---- one file ------------------------------------------------------------------

def test_compress_reports_sizes(tmp_path):
    doc = pymupdf.open("pdf", make_pdf())
    packed = doc.tobytes(garbage=4, deflate=True, deflate_fonts=True, use_objstms=1)
    doc.close()
    source = _write(tmp_path / "a.pdf", packed)
    small = _one(tmp_path, source, "compress")
    assert small.status == "ok" and small.before == len(packed) and small.after <= small.before
    assert os.path.getsize(small.output) == small.after


def test_compress_never_writes_a_larger_file(tmp_path, monkeypatch):
    source = _write(tmp_path / "a.pdf")
    monkeypatch.setattr(PdfDocument, "compressed_bytes", lambda self, level: b"x" * 10_000_000)
    result = _one(tmp_path, source, "compress")
    assert result.message == "Already small; the file was copied unchanged."
    assert result.before == result.after == os.path.getsize(source)


def test_protect_sets_password_and_permissions(tmp_path):
    source = _write(tmp_path / "a.pdf")
    result = _one(tmp_path, source, "protect", open_password="pw-123", allow={"print"})
    assert result.status == "ok" and "pw-123" not in result.message
    doc = pymupdf.open(result.output)
    assert doc.needs_pass and doc.authenticate("pw-123")
    assert not doc.permissions & pymupdf.PDF_PERM_COPY
    doc.close()
    assert "pw-123" not in repr(_job([source], tmp_path, "protect", open_password="pw-123"))


def test_watermark_is_written_into_the_copy(tmp_path):
    source = _write(tmp_path / "a.pdf", make_pdf(pages=2))
    result = _one(tmp_path, source, "watermark", text="DRAFT")
    doc = pymupdf.open(result.output)
    assert all("DRAFT" in page.get_text() for page in doc)
    doc.close()


def test_images_go_into_one_folder_per_pdf_and_never_reuse_one(tmp_path):
    source = _write(tmp_path / "scan.pdf", make_pdf(pages=2))
    first = _one(tmp_path, source, "images", fmt="jpg", dpi=72)
    second = _one(tmp_path, source, "images", fmt="jpg", dpi=72)
    assert first.message == "2 image(s)"
    assert os.path.basename(first.output) == "scan" and os.path.basename(second.output) == "scan (2)"
    assert sorted(os.listdir(first.output)) == ["scan_1.jpg", "scan_2.jpg"]


def test_existing_files_are_not_overwritten(tmp_path):
    source = _write(tmp_path / "a.pdf")
    _write(tmp_path / "out" / "a.pdf", b"keep me")
    result = _one(tmp_path, source, "compress")
    assert os.path.basename(result.output) == "a (2).pdf"
    assert (tmp_path / "out" / "a.pdf").read_bytes() == b"keep me"


def test_signed_files_get_a_note(tmp_path, monkeypatch):
    monkeypatch.setattr(PdfDocument, "has_signatures", lambda self: True)
    result = _one(tmp_path, _write(tmp_path / "a.pdf"), "watermark", text="X")
    assert "signatures are not valid" in result.message


def test_bad_files_are_reported_not_raised(tmp_path):
    damaged = _write(tmp_path / "bad.pdf", b"not a pdf at all")
    locked = _write(tmp_path / "locked.pdf", _encrypted())
    assert "damaged or not a PDF" in _one(tmp_path, damaged, "compress").message
    assert _one(tmp_path, locked, "compress").message == "This PDF is password protected."
    missing = _one(tmp_path, tmp_path / "gone.pdf", "compress")
    assert missing.status == "failed" and "Could not read" in missing.message


def test_write_failure_is_a_per_file_result(tmp_path, monkeypatch):
    def full(_path, _data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(batch, "write_file", full)
    result = _one(tmp_path, _write(tmp_path / "a.pdf"), "compress")
    assert result.status == "failed" and result.message == "Could not write the result: No space left on device"


# ---- folders -------------------------------------------------------------------

def test_find_pdfs_skips_the_output_folder(tmp_path):
    for name in ("b.PDF", "a.pdf", "sub/c.pdf", "out/d.pdf"):
        _write(tmp_path / name, b"x")
    _write(tmp_path / "note.txt", b"x")
    top = find_pdfs(str(tmp_path))
    assert [os.path.basename(p) for p in top] == ["a.pdf", "b.PDF"]
    deep = find_pdfs(str(tmp_path), recursive=True, skip=(str(tmp_path / "out"),))
    assert [os.path.basename(p) for p in deep] == ["a.pdf", "b.PDF", "c.pdf"]


def test_output_folder_must_not_hold_a_source(tmp_path):
    source = _write(tmp_path / "src" / "a.pdf")
    for folder in (str(tmp_path / "src"), str(tmp_path / "SRC") + os.sep + "."):  # however it is spelled
        with pytest.raises(PdfError, match="does not contain any of the source files"):
            BatchRun(_job([source], folder)).start()
    with pytest.raises(PdfError, match="Choose an output folder"):
        BatchRun(_job([source], "")).start()
    _write(tmp_path / "file", b"x")
    with pytest.raises(PdfError, match="Could not create the output folder"):
        BatchRun(_job([source], tmp_path / "file" / "out")).start()
    assert os.listdir(tmp_path / "src") == ["a.pdf"]


# ---- the worker process ----------------------------------------------------------

def test_run_survives_bad_files_and_a_crash(tmp_path):
    files = [_write(tmp_path / "one" / "same.pdf"), _write(tmp_path / "bad.pdf", b"garbage"),
             _write(tmp_path / "crash.pdf"), _write(tmp_path / "locked.pdf", _encrypted()),
             _write(tmp_path / "two" / "same.pdf")]
    before = [open(f, "rb").read() for f in files]
    out = tmp_path / "out"
    i18n.set_language("tr")
    run = BatchRun(_job(files, out, language="tr", crash_on="crash.pdf"))
    run.start()
    events = _finish(run)
    assert [r.status for r in run.results] == ["ok", "failed", "failed", "failed", "ok"]
    assert run.results[3].message == "Bu PDF parola korumalı."  # translated in the worker
    assert "PDF açılamadı" in run.results[1].message
    assert run.results[2].message == i18n.tr("Processing stopped unexpectedly on this file.")
    assert sorted(os.listdir(out)) == ["same (2).pdf", "same.pdf"]
    assert [open(f, "rb").read() for f in files] == before
    assert [e.index for e in events if e.kind == "finished"] == [0, 1, 2, 3, 4]
    run.close()


def test_cancel_stops_at_once_and_keeps_finished_files(tmp_path):
    slow = make_pdf(pages=40)
    files = [_write(tmp_path / "quick.pdf")] + [_write(tmp_path / f"slow{i}.pdf", slow) for i in range(3)]
    out = tmp_path / "out"
    run = BatchRun(_job(files, out, "images", dpi=300))
    run.start()
    _finish(run, until=lambda e: e.kind == "started" and e.index == 1)
    began = time.monotonic()
    run.cancel()
    assert time.monotonic() - began < 3 and run.finished
    events = run.poll()
    assert [r.status for r in run.results] == ["ok", "cancelled", "cancelled", "cancelled"]
    assert [e.result.status for e in events if e.kind == "finished"] == ["cancelled"] * 3
    assert os.listdir(out) == ["quick"]  # no half folder, no temporary folder
    run.close()


def test_a_worker_that_always_dies_does_not_loop(tmp_path):
    files = [_write(tmp_path / f"{i}.pdf") for i in range(2)]
    run = BatchRun(_job(files, tmp_path / "out", crash_on="*"))
    run.start()
    _finish(run)
    assert [r.message for r in run.results] == ["The background process could not be started."] * 2
    assert os.listdir(tmp_path / "out") == []


# ---- the dialog ------------------------------------------------------------------

@pytest.fixture
def dialog(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text: warnings.append(text))
    d = BatchDialog(None, str(tmp_path))
    d.warnings = warnings
    d.opened = []
    d.open_folder = d.opened.append  # never Explorer
    d.show()
    yield d
    d._confirm_stop = lambda: True
    d.reject()
    d.deleteLater()


def _wait(dialog):
    deadline = time.monotonic() + 30
    while dialog.running:
        assert time.monotonic() < deadline
        QApplication.processEvents()
        time.sleep(0.01)


def test_dialog_checks_its_input_before_starting(dialog, tmp_path):
    dialog.start()
    dialog.add_paths([_write(tmp_path / "a.pdf")])
    dialog.action.setCurrentIndex(dialog.action.findData("protect"))
    assert dialog.open_password.isVisible() and not dialog.level.isVisible()
    assert dialog.open_password.echoMode() == dialog.open_password.EchoMode.Password
    dialog.start()  # neither a password nor a restriction
    dialog.open_password.setText("abc")
    dialog.start()
    dialog.action.setCurrentIndex(dialog.action.findData("watermark"))
    dialog.text.setText("  ")
    dialog.start()
    assert dialog.warnings == ["Add at least one PDF file.",
                               "Set a password to open the file, or turn off at least one permission.",
                               "The passwords do not match.", "Enter the watermark text."]
    assert not dialog.running and not (tmp_path / "Leafpen output").exists()


def test_dialog_adds_dropped_folders_once(dialog, tmp_path):
    _write(tmp_path / "in" / "a.pdf")
    _write(tmp_path / "in" / "sub" / "b.pdf")
    _write(tmp_path / "in" / "Leafpen output" / "a.pdf")
    dialog.subfolders.setChecked(True)
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(tmp_path / "in"))])
    drop = QDropEvent(QPoint(5, 5), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    dialog.dropEvent(drop)
    dialog.add_paths([str(tmp_path / "in" / "a.pdf")])
    assert [os.path.basename(p) for p in dialog.paths()] == ["a.pdf", "b.pdf"]
    assert dialog.output.text() == str(tmp_path / "in" / "Leafpen output")
    dialog.files.topLevelItem(0).setSelected(True)
    dialog._remove()
    assert len(dialog.paths()) == 1


def test_dialog_runs_and_summarizes(dialog, tmp_path):
    dialog.add_paths([_write(tmp_path / "a.pdf"), _write(tmp_path / "bad.pdf", b"garbage")])
    dialog.start()
    assert dialog.running and not dialog.start_button.isEnabled() and dialog.close_button.text() == "Cancel"
    _wait(dialog)
    assert dialog.status.text() == "1 done, 1 failed"
    assert dialog.files.topLevelItem(0).text(1).startswith("Done")
    assert dialog.files.topLevelItem(1).text(1).startswith("Failed: ")
    assert not dialog.files.topLevelItem(1).icon(1).isNull()
    assert dialog.start_button.isEnabled() and dialog.close_button.text() == "Close"
    dialog.open_button.click()
    assert dialog.opened == [str(tmp_path / "Leafpen output")]


def test_closing_while_running_asks_then_cancels(dialog, tmp_path):
    slow = make_pdf(pages=40)
    dialog.add_paths([_write(tmp_path / f"{i}.pdf", slow) for i in range(3)])
    dialog.action.setCurrentIndex(dialog.action.findData("images"))
    dialog.dpi.setCurrentIndex(dialog.dpi.findData(300))
    dialog.start()
    dialog._confirm_stop = lambda: False
    dialog.reject()
    assert dialog.isVisible() and dialog.running
    dialog._confirm_stop = lambda: True
    dialog.reject()
    assert not dialog.isVisible() and not dialog.running
    assert _no_temp(tmp_path / "Leafpen output")
