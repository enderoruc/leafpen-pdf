"""Side panels (page thumbnails, bookmarks, form fields) and the find bar."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QScrollArea, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from . import icons, theme

THUMB_WIDTH = 120


class ThumbnailList(QListWidget):
    pageActivated = Signal(int)
    pagesDropped = Signal(list, int)  # pages being moved, index to insert them before

    def __init__(self):
        super().__init__()
        self.doc = None
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setFlow(QListWidget.Flow.TopToBottom)
        self.setWrapping(False)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setIconSize(QSize(THUMB_WIDTH, round(THUMB_WIDTH * 1.42)))
        self.setSpacing(6)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setFixedWidth(THUMB_WIDTH + 52)
        self.setObjectName("pageThumbnails")
        self.itemClicked.connect(lambda item: self.pageActivated.emit(self.row(item)))
        # Drag pages to reorder them. The list itself is not changed by the drop: the
        # document is, and the list is rebuilt from it.
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)  # drawn by paintEvent: Qt's indicator does not suit icon mode
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self._drop_row: int | None = None
        self._queue: list[int] = []
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._render_some)

    # ---- reordering by drag and drop -------------------------------------------------

    def _row_for(self, pos) -> int:
        """Index to insert before for a drop at `pos` (viewport coordinates)."""
        for row in range(self.count()):
            r = self.visualItemRect(self.item(row))
            if pos.y() < r.center().y():
                return row
        return self.count()

    def dragEnterEvent(self, e):
        if e.source() is self:
            e.setDropAction(Qt.DropAction.MoveAction)
            e.accept()
        else:
            e.ignore()  # files from Explorer: the main window opens them

    def dragMoveEvent(self, e):
        if e.source() is not self:
            e.ignore()
            return
        row = self._row_for(e.position().toPoint())
        if row != self._drop_row:
            self._drop_row = row
            self.viewport().update()
        e.setDropAction(Qt.DropAction.MoveAction)
        e.accept()
        # scroll when dragging near the top or bottom edge
        y, h, bar = e.position().y(), self.viewport().height(), self.verticalScrollBar()
        if y < 30:
            bar.setValue(bar.value() - 12)
        elif y > h - 30:
            bar.setValue(bar.value() + 12)

    def dragLeaveEvent(self, e):
        self._drop_row = None
        self.viewport().update()
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        row = self._row_for(e.position().toPoint())
        self._drop_row = None
        self.viewport().update()
        if e.source() is not self:
            e.ignore()
            return
        # Report a copy so Qt does not remove the dragged items itself.
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        pages = self.selected_pages()
        if pages:
            self.pagesDropped.emit(pages, row)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._drop_row is None or not self.count():
            return
        if self._drop_row < self.count():
            y = self.visualItemRect(self.item(self._drop_row)).top() - self.spacing() // 2
        else:
            y = self.visualItemRect(self.item(self.count() - 1)).bottom() + self.spacing() // 2
        p = QPainter(self.viewport())
        p.setPen(QPen(QColor(theme.current().accent), 3))
        p.drawLine(8, y, self.viewport().width() - 8, y)
        p.end()

    def set_document(self, doc, pictures: list[QIcon] | None = None):
        """Show another document; `pictures` are its thumbnails from an earlier `pictures()`."""
        self._queue.clear()
        self.clear()  # its selected pages belong to the previous document
        self.doc = doc
        self.refresh()
        if pictures is not None and len(pictures) == self.count():
            self._queue.clear()
            for row, picture in enumerate(pictures):
                self.item(row).setIcon(picture)

    def pictures(self) -> list[QIcon] | None:
        """The thumbnails, if all of them are up to date."""
        return None if self._queue else [self.item(row).icon() for row in range(self.count())]

    def refresh(self, pages: list[int] | None = None):
        """Rebuild all thumbnails, or only re-render `pages`."""
        if self.doc is None:
            self.clear()
            return
        if pages is None or self.count() != self.doc.page_count:
            selected = self.selected_pages()
            self.clear()
            for i in range(self.doc.page_count):
                item = QListWidgetItem(self._placeholder(i), str(i + 1))
                item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
                self.addItem(item)
            for i in selected:
                if i < self.count():
                    self.item(i).setSelected(True)
            pages = list(range(self.doc.page_count))
        self._queue = [p for p in pages if p not in self._queue] + self._queue
        self._timer.start()

    def _placeholder(self, pno: int) -> QIcon:
        w, h = self.doc.page_size(pno)
        pix = QPixmap(THUMB_WIDTH, max(1, round(THUMB_WIDTH * h / w)))
        pix.fill(QColor("white"))
        return QIcon(pix)

    def _render_some(self):
        for _ in range(4):
            if not self._queue or self.doc is None:
                self._timer.stop()
                return
            pno = self._queue.pop(0)
            if pno >= self.count():
                continue
            w, _h = self.doc.page_size(pno)
            pix = self.doc.render(pno, THUMB_WIDTH / w)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            self.item(pno).setIcon(QIcon(QPixmap.fromImage(img)))

    def selected_pages(self) -> list[int]:
        return sorted(self.row(i) for i in self.selectedItems())

    def show_current(self, pno: int):
        """Follow scrolling without destroying a deliberate multi-selection."""
        if len(self.selectedItems()) <= 1 and 0 <= pno < self.count():
            self.blockSignals(True)
            self.setCurrentRow(pno)
            self.blockSignals(False)


class BookmarkPanel(QWidget):
    """The document outline. Indexes refer to positions in `PdfDocument.bookmarks()`."""
    pageActivated = Signal(int)
    addRequested = Signal(object)  # index to insert after, or None
    renameRequested = Signal(int)
    deleteRequested = Signal(int)

    def __init__(self):
        super().__init__()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemClicked.connect(self._activate)
        self.tree.itemActivated.connect(self._activate)
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self._add, self._rename, self._delete = QToolButton(), QToolButton(), QToolButton()
        self._add.setToolTip(tr("Add a bookmark to the current page"))
        self._add.clicked.connect(lambda: self.addRequested.emit(self.current_index()))
        self._rename.setToolTip(tr("Rename"))
        self._rename.clicked.connect(lambda: self._emit_selected(self.renameRequested))
        self._delete.setToolTip(tr("Delete"))
        self._delete.clicked.connect(lambda: self._emit_selected(self.deleteRequested))
        row = QHBoxLayout()
        row.setSpacing(2)
        for b in (self._add, self._rename, self._delete):
            b.setIconSize(icons.ICON_SIZE)
            b.setAccessibleName(b.toolTip())
            row.addWidget(b)
        row.addStretch()
        self._renew_icons()
        theme.changed.connect(self._renew_icons)
        self._empty = QLabel(tr("No bookmarks. Use Add to bookmark the current page."))
        self._empty.setWordWrap(True)
        self._empty.setStyleSheet("color: palette(placeholder-text); padding: 6px;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.addLayout(row)
        lay.addWidget(self._empty)
        lay.addWidget(self.tree, 1)
        self.set_bookmarks([], enabled=False)

    def _renew_icons(self):
        for b, name in ((self._add, "plus"), (self._rename, "pen"), (self._delete, "trash")):
            b.setIcon(icons.icon(name))

    def set_bookmarks(self, bookmarks, enabled: bool = True) -> None:
        selected = self.current_index()
        self.tree.clear()
        parents: list[QTreeWidgetItem] = []
        for i, b in enumerate(bookmarks):
            item = QTreeWidgetItem([b.title])
            item.setData(0, Qt.ItemDataRole.UserRole, i)
            item.setData(0, Qt.ItemDataRole.UserRole + 1, b.page)
            if b.page >= 0:
                item.setToolTip(0, tr("Page {number}", number=b.page + 1))
            del parents[b.level - 1:]
            if parents:
                parents[-1].addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            parents.append(item)
            if i == selected:
                self.tree.setCurrentItem(item)
        self.tree.expandAll()
        self._empty.setVisible(enabled and not bookmarks)
        self._add.setEnabled(enabled)
        self._update_buttons()

    def current_index(self) -> int | None:
        item = self.tree.currentItem()
        return None if item is None or not item.isSelected() else item.data(0, Qt.ItemDataRole.UserRole)

    def _update_buttons(self):
        has = self.current_index() is not None
        self._rename.setEnabled(has)
        self._delete.setEnabled(has)

    def _emit_selected(self, signal):
        index = self.current_index()
        if index is not None:
            signal.emit(index)

    def _activate(self, item: QTreeWidgetItem, _column: int = 0):
        page = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if page is not None and page >= 0:
            self.pageActivated.emit(page)


class FindBar(QFrame):
    """Search field with previous/next and "mark all for redaction", and a second row for replacing."""
    searchRequested = Signal(str)
    nextRequested = Signal()
    previousRequested = Signal()
    redactAllRequested = Signal()
    replaceRequested = Signal(str, bool)  # new text, every match
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("findBar")
        self.setStyleSheet("#findBar { border-bottom: 1px solid palette(mid); }")
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(tr("Find in document"))
        self.edit.setClearButtonEnabled(True)
        self.edit.setFixedWidth(280)
        self.edit.returnPressed.connect(self._enter)
        self.edit.installEventFilter(self)
        self.replacement = QLineEdit()
        self.replacement.setPlaceholderText(tr("Replace with"))
        self.replacement.setAccessibleName(tr("Replace with"))
        self.replacement.setClearButtonEnabled(True)
        self.replacement.setFixedWidth(280)
        self.replacement.returnPressed.connect(lambda: self._replace(False))
        self.replacement.installEventFilter(self)
        self.replace_one = QPushButton(tr("Replace"))
        self.replace_one.setToolTip(tr("Replace this match and go to the next one"))
        self.replace_one.clicked.connect(lambda: self._replace(False))
        self.replace_all = QPushButton(tr("Replace all"))
        self.replace_all.clicked.connect(lambda: self._replace(True))
        self.toggle = QPushButton(tr("Replace…"))
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(lambda on: self.replace_row.setVisible(on))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(300)
        self._timer.timeout.connect(lambda: self.searchRequested.emit(self.edit.text()))
        self.edit.textChanged.connect(lambda _t: self._timer.start())
        prev = QToolButton()
        prev.setText("▲")
        prev.setToolTip(tr("Previous (Shift+Enter)"))
        prev.clicked.connect(self.previousRequested)
        nxt = QToolButton()
        nxt.setText("▼")
        nxt.setToolTip(tr("Next (Enter)"))
        nxt.clicked.connect(self.nextRequested)
        self.status = QLabel()
        self.redact = QPushButton(tr("Mark all for redaction"))
        self.redact.setToolTip(tr("Mark every match for redaction. Nothing is removed until you apply "
                                  "the redactions."))
        self.redact.clicked.connect(self.redactAllRequested)
        close = QToolButton()
        close.setText("✕")
        close.setToolTip(tr("Close (Esc)"))
        close.clicked.connect(self.close_bar)
        lay = QHBoxLayout()
        for w in (self.edit, prev, nxt, self.status):
            lay.addWidget(w)
        lay.addStretch()
        for w in (self.toggle, self.redact, close):
            lay.addWidget(w)
        self.replace_row = QWidget()
        row = QHBoxLayout(self.replace_row)
        row.setContentsMargins(0, 0, 0, 0)
        for w in (self.replacement, self.replace_one, self.replace_all):
            row.addWidget(w)
        row.addStretch()
        self.replace_row.hide()
        rows = QVBoxLayout(self)
        rows.setContentsMargins(8, 3, 8, 3)
        rows.setSpacing(4)
        rows.addLayout(lay)
        rows.addWidget(self.replace_row)
        self.set_status(None)

    def open_bar(self, replace: bool = False):
        self.show()
        if replace:
            self.toggle.setChecked(True)
        self.edit.setFocus()
        self.edit.selectAll()

    def set_text(self, text: str):
        """Fill in the search text without searching for it."""
        self.edit.setText(text)
        self._timer.stop()

    def close_bar(self):
        self._timer.stop()
        self.hide()
        self.closed.emit()

    def _replace(self, every: bool):
        if self._timer.isActive():  # the matches on the screen are not for what was just typed
            self._timer.stop()
            self.searchRequested.emit(self.edit.text())
        else:
            self.replaceRequested.emit(self.replacement.text(), every)

    def _enter(self):
        if self._timer.isActive():  # search for what was just typed first
            self._timer.stop()
            self.searchRequested.emit(self.edit.text())
        elif QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.previousRequested.emit()
        else:
            self.nextRequested.emit()

    def set_status(self, current: int | None, total: int = 0):
        if not self.edit.text().strip():
            self.status.clear()
        elif total == 0:
            self.status.setText(tr("No matches"))
        else:
            self.status.setText(tr("{current} of {total}", current=(current or 0) + 1, total=total))
        for button in (self.redact, self.replace_one, self.replace_all):
            button.setEnabled(total > 0)

    def eventFilter(self, obj, e):
        # Esc is also the Browse tool's shortcut; claim it while typing so it closes the bar.
        if obj in (self.edit, self.replacement) and e.type() == QEvent.Type.ShortcutOverride and e.key() == Qt.Key.Key_Escape:
            e.accept()
            return True
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return
        super().keyPressEvent(e)


class FormPanel(QWidget):
    applyRequested = Signal(dict)
    addFieldRequested = Signal()

    def __init__(self):
        super().__init__()
        self._editors: dict[str, tuple[str, QWidget]] = {}
        self._form_host = QWidget()
        self._form = QFormLayout(self._form_host)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._form_host)
        self._apply = QPushButton(tr("Apply form"))
        self._apply.clicked.connect(self._emit)
        add = QPushButton(tr("Add field…"))
        add.setToolTip(tr("Draw a new form field on the page"))
        add.clicked.connect(self.addFieldRequested)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(scroll, 1)
        lay.addWidget(self._apply)
        lay.addWidget(add)

    def set_fields(self, fields) -> None:
        while self._form.rowCount():
            self._form.removeRow(0)
        self._editors.clear()
        for f in fields:
            if f.kind == "text":
                ed = QLineEdit(str(f.value))
            elif f.kind == "checkbox":
                ed = QCheckBox()
                ed.setChecked(bool(f.value))
            else:
                ed = QComboBox()
                if f.kind == "radio":
                    ed.addItem(tr("— none selected —"), None)
                for c in f.choices:
                    ed.addItem(c, c)
                idx = ed.findData(f.value)
                if idx < 0 and f.value:  # keep a value that is not among the choices
                    ed.addItem(str(f.value), f.value)
                    idx = ed.count() - 1
                ed.setCurrentIndex(max(idx, 0))
            ed.setEnabled(not f.readonly)
            label = QLabel(f"{f.name} <span style='color:gray'>{tr('(p. {page})', page=f.page + 1)}</span>")
            label.setToolTip(f.name)
            self._form.addRow(label, ed)
            self._editors[f.name] = (f.kind, ed)

    def _emit(self):
        values = {}
        for name, (kind, ed) in self._editors.items():
            if not ed.isEnabled():
                continue
            if kind == "text":
                values[name] = ed.text()
            elif kind == "checkbox":
                values[name] = ed.isChecked()
            else:
                values[name] = ed.currentData()
        self.applyRequested.emit(values)
