import os
import shutil
import subprocess
import sys
import time
from collections import namedtuple
from pathlib import Path

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from leafpen.core import autosave  # noqa: E402
from leafpen.core.document import PdfDocument, PdfError  # noqa: E402
from leafpen.ui import recovery  # noqa: E402

from .conftest import make_pdf  # noqa: E402
from .test_main_window import _open, window  # noqa: E402,F401


def _crash(store):
    """What is left when the process of this store disappears."""
    store._writer.shutdown(wait=True)
    store._own_lock.unlock()
    store._own_lock = store._dir = None


def _copies(folder):
    return sorted(p for p in folder.rglob("*.pdf"))


def _wait(condition):
    end = time.monotonic() + 5
    while not condition() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    assert condition()


# ---- the store ------------------------------------------------------------------------------------

def test_copies_of_a_crashed_instance_are_found_once(_recovery_folder, tmp_path):
    doc = tmp_path / "a.pdf"
    doc.write_bytes(b"original")
    first = autosave.Store()
    first.write("k", b"copy", str(doc), autosave.file_stamp(str(doc))).result()
    second, third = autosave.Store(), autosave.Store()
    assert second.abandoned() == []  # still running
    _crash(first)
    (copy,) = second.abandoned()
    assert copy.read() == b"copy" and copy.path == str(doc) and not copy.original_changed()
    assert third.abandoned() == []  # taken over by the second instance
    doc.write_bytes(b"changed since")
    assert copy.original_changed()
    second.close()  # "not now"
    (again,) = third.abandoned()
    again.discard()
    third.close()
    assert list(_recovery_folder.iterdir()) == []


def test_a_normal_close_leaves_nothing(_recovery_folder):
    store = autosave.Store()
    store.write("k", b"copy", None, None).result()
    store.close()
    assert list(_recovery_folder.iterdir()) == []


def test_a_killed_process_is_recognized(_recovery_folder):
    code = ("import os, sys, pathlib; from leafpen.core import autosave\n"
            "autosave.folder = lambda: pathlib.Path(sys.argv[1])\n"
            "s = autosave.Store(); s.write('k', b'copy', None, None).result(); os._exit(1)")
    subprocess.run([sys.executable, "-c", code, str(_recovery_folder)], cwd=Path(__file__).parents[1])
    (copy,) = autosave.Store().abandoned()
    assert copy.read() == b"copy"


def test_damaged_records_are_ignored(_recovery_folder):
    folder = _recovery_folder / "old"
    folder.mkdir()
    (folder / "x.json").write_text("{not json")
    (folder / "y.json").write_text('{"path": null, "saved_at": 1, "original": null}')  # its PDF is missing
    assert autosave.Store().abandoned() == []


def test_a_full_disk_is_an_error_and_keeps_the_older_copy(_recovery_folder, monkeypatch):
    store = autosave.Store()
    store.write("k", b"older", None, None).result()
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: usage(1, 1, 0))
    with pytest.raises(PdfError):
        store.write("k", b"newer", None, None).result()
    assert _copies(_recovery_folder)[0].read_bytes() == b"older"


# ---- in the window ------------------------------------------------------------------------------------

@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(recovery, "QUIET_MS", 1)


def _edit(window, degrees=90):  # noqa: F811
    window._run(lambda: window.doc.rotate_pages([0], degrees))


def test_edits_are_copied_and_the_file_is_not_touched(quick, window, tmp_path, _recovery_folder):  # noqa: F811
    path = _open(window, tmp_path)
    before = path.read_bytes()
    assert _copies(_recovery_folder) == []
    _edit(window)
    entry = window.autosave._entries[window._shown_tab]
    _wait(lambda: entry.copied == window.doc.revision)
    (copy,) = _copies(_recovery_folder)
    assert pymupdf.open(copy)[0].rotation == 90 and path.read_bytes() == before
    _edit(window)
    _wait(lambda: entry.copied == window.doc.revision)
    assert pymupdf.open("pdf", copy.read_bytes())[0].rotation == 180


@pytest.mark.parametrize("how", ["save", "undo", "close"])
def test_the_copy_goes_when_nothing_is_unsaved(quick, window, tmp_path, how, _recovery_folder):  # noqa: F811
    _open(window, tmp_path)
    _edit(window)
    _wait(lambda: _copies(_recovery_folder) and window.autosave._entries[window._shown_tab].copied is not None)
    window._confirm_discard = lambda: True
    {"save": window.save, "undo": window.undo, "close": window.close_tab}[how]()
    _wait(lambda: _copies(_recovery_folder) == [])


def test_waits_for_a_pause_but_not_forever(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    _edit(window)
    timer, entry = window.autosave._timer, window.autosave._entries[window._shown_tab]
    assert timer.isActive() and timer.interval() == recovery.QUIET_MS and entry.copied is None
    entry.changed_at -= recovery.LONGEST_WAIT
    _edit(window)
    assert timer.interval() == 200


def test_errors_are_reported_once_and_tried_again(quick, window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    said = []
    window.autosave.failed.connect(said.append)
    monkeypatch.setattr(recovery, "RETRY", 0.0)
    with monkeypatch.context() as broken:
        broken.setattr(autosave, "write_file", lambda *_a: (_ for _ in ()).throw(OSError("disk error")))
        _edit(window)
        entry = window.autosave._entries[window._shown_tab]
        _wait(lambda: said)
    window.autosave._timer.start(1)
    _wait(lambda: entry.copied == window.doc.revision)
    assert said == ["disk error"]


def _crashed_copy(tmp_path, protect=False):
    """An instance edits a document and disappears."""
    path = tmp_path / "work.pdf"
    data = make_pdf(pages=2)
    password = "secret" if protect else None
    path.write_bytes(PdfDocument(data).protected_bytes(password, {"print"}, "owner") if protect else data)
    doc = PdfDocument.open(str(path), password)
    doc.rotate_pages([0], 90)
    store = autosave.Store()
    store.write("k", doc.recovery_bytes(), str(path), autosave.file_stamp(str(path))).result()
    _crash(store)
    return path


def _offer(window, monkeypatch, act):  # noqa: F811
    monkeypatch.setattr(recovery.RecoveryDialog, "exec", act)
    window.offer_recovery()


def test_restoring_opens_an_unsaved_document(window, tmp_path, monkeypatch, _recovery_folder):  # noqa: F811
    path = _crashed_copy(tmp_path)
    before = path.read_bytes()
    _offer(window, monkeypatch, lambda dlg: True)
    assert window.doc.dirty and window.doc.path == str(path) and window.doc._doc[0].rotation == 90
    assert window.doc.disk_bytes == before == path.read_bytes()
    _wait(lambda: window.autosave._entries[window._shown_tab].replaces is None)
    assert len(_copies(_recovery_folder)) == 1  # its own copy took the place of the old one
    assert window.save() and pymupdf.open(path)[0].rotation == 90
    _wait(lambda: _copies(_recovery_folder) == [])


def test_a_file_that_changed_since_is_not_overwritten(window, tmp_path, monkeypatch):  # noqa: F811
    path = _crashed_copy(tmp_path)
    path.write_bytes(make_pdf(pages=5))
    _offer(window, monkeypatch, lambda dlg: "separate" in dlg.list.item(0).text())
    assert window.doc.path is None and window.doc.dirty
    assert window.tabs.bar.tabText(0) == "work (restored).pdf" in window.windowTitle()


def test_not_now_keeps_the_copy_and_delete_removes_it(window, tmp_path, monkeypatch, _recovery_folder):  # noqa: F811
    _crashed_copy(tmp_path)
    _offer(window, monkeypatch, lambda dlg: False)
    assert window.doc is None and len(_copies(_recovery_folder)) == 1
    window.autosave.store.close()
    window.autosave.store = autosave.Store()
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.StandardButton.Yes)
    _offer(window, monkeypatch, lambda dlg: dlg._delete())
    assert _copies(_recovery_folder) == []


def test_copies_of_protected_documents_stay_encrypted(window, tmp_path, monkeypatch, _recovery_folder):  # noqa: F811
    _crashed_copy(tmp_path, protect=True)
    (copy,) = _copies(_recovery_folder)
    raw = pymupdf.open(copy)
    assert raw.needs_pass and not raw.authenticate("wrong") and raw.authenticate("secret")
    asked = []
    monkeypatch.setattr("leafpen.ui.main_window.QInputDialog.getText",
                        lambda *_a, **_k: (asked.append(1), ("secret", True))[1])
    _offer(window, monkeypatch, lambda dlg: True)
    assert asked and window.doc.password == "secret" and not window.doc.can_copy
    window._confirm_discard = lambda: True


def test_restrictions_without_an_open_password_are_kept():
    doc = PdfDocument(PdfDocument(make_pdf()).protected_bytes("", {"print"}, "owner"))
    doc.rotate_pages([0], 90)
    assert not PdfDocument(doc.recovery_bytes()).can_copy
