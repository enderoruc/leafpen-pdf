"""Keeps recovery copies of unsaved documents up to date, and offers them after a crash."""
from __future__ import annotations

import datetime
import os
import time
import uuid
from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QVBoxLayout)

from .. import APP_NAME
from ..core import autosave
from ..i18n import fmt_datetime, tr
from .tabs import DocTab

QUIET_MS = 2500  # a copy is written this long after the last edit...
LONGEST_WAIT = 20.0  # ...but not later than this many seconds after the first one
RETRY = 60.0  # after an error, such as a full disk


@dataclass
class _Entry:
    key: str
    original: list | None  # the file on disk when it was opened or saved
    saved: int  # the document revision that is on disk
    copied: int | None = None  # the revision of the recovery copy
    changed_at: float | None = None  # when the oldest edit that is not in the copy was made
    not_before: float = 0.0
    writing: bool = False
    replaces: autosave.Copy | None = None  # the older copy this document was restored from


class AutoSaver(QObject):
    """Follows the open tabs: call `sync()` whenever a document was changed, saved, opened or closed."""
    failed = Signal(str)
    _written = Signal(object, int, object)  # DocTab, revision, error or None (from the writer thread)

    def __init__(self, parent, tabs):
        super().__init__(parent)
        self._tabs = tabs  # () -> list[DocTab]
        self.store = autosave.Store()
        self._entries: dict[DocTab, _Entry] = {}
        self._warned = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)
        self._written.connect(self._on_written)

    def sync(self):
        tabs = self._tabs()
        for tab in [t for t in self._entries if t not in tabs]:
            self._forget(tab)
            del self._entries[tab]
        waiting = False
        for tab in tabs:
            doc, entry = tab.doc, self._entries.get(tab)
            if entry is None:
                entry = self._entries[tab] = _Entry(uuid.uuid4().hex, autosave.file_stamp(doc.path), doc.revision)
            if not doc.dirty:
                if entry.saved != doc.revision or entry.copied is not None:
                    self._forget(tab)
                    entry.original, entry.saved = autosave.file_stamp(doc.path), doc.revision
            elif entry.copied != doc.revision:
                entry.changed_at = entry.changed_at or time.monotonic()
                waiting = True
        if waiting:
            self._schedule()

    def adopt(self, tab: DocTab, copy: autosave.Copy):
        """`tab` was restored from `copy`, which is kept until the document has a copy of its own."""
        self.sync()
        self._entries[tab].replaces = copy
        self._entries[tab].original = copy.original
        self._save(tab)

    def _forget(self, tab: DocTab):
        entry = self._entries[tab]
        self.store.remove(entry.key)
        entry.copied = entry.changed_at = None
        if entry.replaces is not None:
            entry.replaces.discard()
            entry.replaces = None

    def _due(self) -> list[tuple[DocTab, _Entry]]:
        return [(t, e) for t, e in self._entries.items() if t.doc.dirty and e.copied != t.doc.revision and not e.writing]

    def _schedule(self):
        """Wait for a pause in the editing, but not forever."""
        due = self._due()
        if not due:
            return
        now = time.monotonic()
        latest = min(max(e.changed_at + LONGEST_WAIT, e.not_before) for _, e in due if e.changed_at is not None)
        self._timer.start(round(max(200, min(QUIET_MS, (latest - now) * 1000))))

    def _tick(self):
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:  # never interrupt a drag
            self._timer.start(500)
            return
        now = time.monotonic()
        for tab, entry in self._due():
            if entry.not_before <= now:
                self._save(tab)
        waiting = [e.not_before for _, e in self._due()]
        if waiting:
            self._timer.start(round(max(500, (min(waiting) - now) * 1000)))

    def _save(self, tab: DocTab):
        entry, revision = self._entries[tab], tab.doc.revision
        started = time.monotonic()
        data = tab.doc.recovery_bytes()
        now = time.monotonic()
        entry.not_before = now + 20 * (now - started)  # a very large document is copied less often
        entry.changed_at, entry.writing = None, True
        future = self.store.write(entry.key, data, tab.doc.path, entry.original)
        future.add_done_callback(lambda f: self._written.emit(tab, revision, f.exception()))

    def _on_written(self, tab: DocTab, revision: int, error):
        entry = self._entries.get(tab)
        if entry is None:
            return
        entry.writing = False
        if error is None:
            self._warned = False
            if tab.doc.dirty:
                entry.copied = revision
            else:  # saved meanwhile
                self.store.remove(entry.key)
            if entry.replaces is not None:
                entry.replaces.discard()
                entry.replaces = None
        else:
            entry.not_before = time.monotonic() + RETRY
            if not self._warned:  # once, not every minute
                self._warned = True
                self.failed.emit(str(error))
        self.sync()

    def close(self):
        """The window was closed normally: nothing to recover."""
        self._timer.stop()
        for tab in self._entries:
            if self._entries[tab].replaces is not None:
                self._entries[tab].replaces.discard()
        self._entries.clear()
        self.store.close()


class RecoveryDialog(QDialog):
    """Lists unsaved documents of a session that ended unexpectedly. Result: `chosen()` after accept."""

    def __init__(self, parent, copies: list[autosave.Copy]):
        super().__init__(parent)
        self.setWindowTitle(tr("Restore unsaved documents"))
        intro = QLabel(tr("{name} closed unexpectedly last time. These documents had changes that were not saved.",
                          name=APP_NAME))
        intro.setWordWrap(True)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Unsaved documents"))
        self.list.setSpacing(2)
        for copy in copies:
            when = fmt_datetime(datetime.datetime.fromtimestamp(copy.saved_at))
            text = (copy.name or tr("Untitled")) + "\n" + tr("Last change: {when}", when=when)
            if copy.path:
                text += "  ·  " + os.path.dirname(copy.path)
            if copy.original_changed():
                text += "\n" + tr("The file was changed after that; the restored version opens as a separate document.")
            item = QListWidgetItem(text)
            item.setToolTip(copy.path or "")
            item.setData(Qt.ItemDataRole.UserRole, copy)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(item)
        note = QLabel(tr("Your files are not changed until you save."))
        note.setStyleSheet("color: palette(placeholder-text);")
        self.restore_button = QPushButton(tr("Restore"))
        self.restore_button.setObjectName("primaryButton")
        self.restore_button.setDefault(True)
        self.restore_button.clicked.connect(self.accept)
        later = QPushButton(tr("Not now"))
        later.clicked.connect(self.reject)
        delete = QPushButton(tr("Delete"))
        delete.clicked.connect(self._delete)
        for b in (later, delete):
            b.setAutoDefault(False)
        self.list.itemChanged.connect(lambda _i: self.restore_button.setEnabled(bool(self.chosen())))
        row = QHBoxLayout()
        row.addWidget(delete)
        row.addStretch()
        row.addWidget(later)
        row.addWidget(self.restore_button)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        for w in (intro, self.list, note):
            lay.addWidget(w)
        lay.addLayout(row)
        self.resize(560, 320)

    def chosen(self) -> list[autosave.Copy]:
        items = [self.list.item(i) for i in range(self.list.count())]
        return [i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked]

    def _delete(self):
        """Throw away the ticked copies."""
        chosen = self.chosen()
        if not chosen or QMessageBox.question(
                self, APP_NAME, tr("Delete the unsaved changes of {count} document(s)? This cannot be undone.",
                                   count=len(chosen))) != QMessageBox.StandardButton.Yes:
            return
        for copy in chosen:
            copy.discard()
        for i in reversed(range(self.list.count())):
            if self.list.item(i).checkState() == Qt.CheckState.Checked:
                self.list.takeItem(i)
        if not self.list.count():
            self.reject()


def offer(window) -> None:
    """At start: let the user restore what a crashed session left behind."""
    copies = window.autosave.store.abandoned()
    if not copies:
        return
    dlg = RecoveryDialog(window, copies)
    if dlg.exec():
        for copy in dlg.chosen():
            restore(window, copy)


def restore(window, copy: autosave.Copy) -> bool:
    """Open a recovery copy as an unsaved document in a new tab."""
    try:
        data = copy.read()
    except OSError as e:
        window.statusBar().showMessage(tr("Could not read the file: {error}", error=e), 8000)
        return False
    doc = window._load_document(copy.path or tr("Untitled"), data)
    if doc is None:
        return False
    on_disk = None
    if copy.path and not copy.original_changed():
        try:
            with open(copy.path, "rb") as f:
                on_disk = f.read()
        except OSError:
            pass
    doc.mark_recovered(on_disk)
    tab = DocTab(doc)
    if copy.path is None or copy.original_changed() or window.tabs.find(copy.path):
        doc.path = None  # never save over a file that has other content by now
        stem, ext = os.path.splitext(copy.name or tr("Untitled") + ".pdf")
        tab.title = tr("{name} (restored)", name=stem) + ext
    window.tabs.add(tab)
    window.autosave.adopt(tab, copy)
    return True
