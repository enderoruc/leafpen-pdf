"""The "Batch processing" dialog: one action on many PDFs (the work is in `core.batch`)."""
from __future__ import annotations

import os

from PySide6.QtCore import QLocale, QRect, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QSpinBox, QStyledItemDelegate,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, i18n
from ..core.batch import BatchJob, BatchRun, FileResult, find_pdfs
from ..core.document import PdfError
from ..i18n import tr
from . import icons, theme
from .dialogs import ColorButton, rgb, warn

_PATH = Qt.ItemDataRole.UserRole
_STATE = Qt.ItemDataRole.UserRole + 1
_STATUS_ICONS = {"waiting": "file", "working": "rotate_right", "ok": "check", "failed": "close",
                 "cancelled": "minus"}


def _size(n: int) -> str:
    language = QLocale.Language.Turkish if i18n.language() == "tr" else QLocale.Language.English
    return QLocale(language).formattedDataSize(n, 1, QLocale.DataSizeFormat.DataSizeTraditionalFormat)


def _status_icon(state: str) -> QIcon:
    t = theme.current()
    result = QIcon()
    for mode, color in ((QIcon.Mode.Normal, t.text), (QIcon.Mode.Selected, t.on_accent)):
        result.addPixmap(icons.pixmap(_STATUS_ICONS[state], color), mode)
    return result


class _Wrap(QStyledItemDelegate):
    """Rows grow to show a long status, such as the reason a file failed."""

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        text = index.data() or ""
        icon = 30 if index.data(Qt.ItemDataRole.DecorationRole) else 8
        width = max(self.parent().columnWidth(index.column()) - icon - 8, 60)
        flags = Qt.TextFlag.TextWordWrap
        if index.column() == 1 and text:
            height = option.fontMetrics.boundingRect(QRect(0, 0, width, 10000), flags, text).height()
            hint.setHeight(max(hint.height(), height + 8))
        return QSize(hint.width(), max(hint.height(), 28))


class _FileTree(QTreeWidget):
    def __init__(self):
        super().__init__()
        self.setColumnCount(2)
        self.setHeaderLabels([tr("File"), tr("Status")])
        self.setRootIsDecorated(False)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setItemDelegate(_Wrap(self))
        header = self.header()
        header.setSectionsMovable(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setStretchLastSection(True)
        self.setAccessibleName(tr("Files"))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.setColumnWidth(0, int(self.viewport().width() * 0.4))
        self.scheduleDelayedItemsLayout()

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.topLevelItemCount():
            p = QPainter(self.viewport())
            p.setPen(QColor(theme.current().muted))
            p.drawText(self.viewport().rect().adjusted(16, 8, -16, -8),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       tr("Drop PDF files or folders here, or use the buttons below."))


class BatchDialog(QDialog):
    def __init__(self, parent, start_dir: str):
        super().__init__(parent)
        self.setWindowTitle(tr("Batch processing"))
        self.setAcceptDrops(True)
        self.start_dir = start_dir
        self._run: BatchRun | None = None
        self._output = ""  # output folder of the last run
        self._output_chosen = False  # by the user; until then it follows the first file
        self._muted: list[QLabel] = []
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._poll)

        self.files = _FileTree()
        self.add_files_button = self._button(tr("Add files…"), self._add_files)
        self.add_folder_button = self._button(tr("Add folder…"), self._add_folder)
        self.subfolders = QCheckBox(tr("Include subfolders"))
        self.remove_button = self._button(tr("Remove"), self._remove)
        delete = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.files)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self._remove)
        file_row = QHBoxLayout()
        for widget in (self.add_files_button, self.add_folder_button, self.subfolders):
            file_row.addWidget(widget)
        file_row.addStretch()
        file_row.addWidget(self.remove_button)

        self.options = self._build_options()

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.setAccessibleName(tr("Progress"))
        self.status = QLabel()
        self.status.setWordWrap(True)

        self.open_button = self._button(tr("Open folder"), lambda: self.open_folder(self._output))
        self.start_button = self._button(tr("Start"), self.start)
        self.start_button.setObjectName("primaryButton")
        self.start_button.setAutoDefault(True)
        self.start_button.setDefault(True)
        self.close_button = self._button(tr("Close"), self._close_or_cancel)
        bottom = QHBoxLayout()
        bottom.addWidget(self.open_button)
        bottom.addStretch()
        bottom.addWidget(self.start_button)
        bottom.addWidget(self.close_button)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Plain)
        self._line = line
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        lay.addWidget(self.files, 1)
        lay.addLayout(file_row)
        lay.addWidget(line)
        lay.addWidget(self.options_box)
        lay.addWidget(self.progress)
        lay.addWidget(self.status)
        lay.addLayout(bottom)

        self.progress.hide()
        self.status.hide()
        self.open_button.hide()
        theme.changed.connect(self._restyle)
        app = QApplication.instance()
        app.aboutToQuit.connect(self._stop)
        self._restyle()
        self._show_action()
        self.resize(720, 660)

    # ---- layout ------------------------------------------------------------

    def _button(self, text: str, slot) -> QPushButton:
        button = QPushButton(text)
        button.setAutoDefault(False)  # Enter must not press whichever button comes first
        button.clicked.connect(lambda _checked=False: slot())
        return button

    def _hint(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        self._muted.append(label)
        return label

    def _build_options(self) -> QFormLayout:
        self.options_box = QWidget()
        form = QFormLayout(self.options_box)
        form.setContentsMargins(0, 0, 0, 0)
        self.action = QComboBox()
        for text, key in ((tr("Reduce file size"), "compress"), (tr("Protect with password"), "protect"),
                          (tr("Add watermark"), "watermark"), (tr("Export pages as images"), "images"),
                          (tr("Convert to Word"), "word"), (tr("Convert to Excel"), "excel")):
            self.action.addItem(text, key)
        form.addRow(tr("Action:"), self.action)
        self._rows: list[tuple[str, QWidget]] = []

        def row(action: str, label: str | None, widget: QWidget):
            form.addRow(widget) if label is None else form.addRow(label, widget)
            self._rows.append((action, widget))

        def box(*widgets) -> QWidget:
            holder = QWidget()
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            for w in widgets:
                lay.addWidget(QLabel(w)) if isinstance(w, str) else lay.addWidget(w)
            lay.addStretch()
            return holder

        def spin(low: int, high: int, value: int, suffix: str, name: str) -> QSpinBox:
            s = QSpinBox()
            s.setRange(low, high)
            s.setValue(value)
            s.setSuffix(suffix)
            s.setAccessibleName(name)
            return s

        self.level = QComboBox()
        self.level.addItem(tr("High quality (images up to 200 dpi)"), "high")
        self.level.addItem(tr("Balanced (images up to 150 dpi)"), "medium")
        self.level.addItem(tr("Smallest file (images up to 96 dpi)"), "low")
        self.level.setCurrentIndex(1)
        row("compress", tr("Quality:"), self.level)

        self.open_password, self.repeat, self.owner_password = QLineEdit(), QLineEdit(), QLineEdit()
        for edit in (self.open_password, self.repeat, self.owner_password):
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.owner_password.setPlaceholderText(tr("Optional"))
        self.allow = {
            "print": QCheckBox(tr("Printing")),
            "copy": QCheckBox(tr("Copying text and images")),
            "modify": QCheckBox(tr("Editing and organizing pages")),
            "annotate": QCheckBox(tr("Comments and filling in forms")),
        }
        allow = QWidget()
        grid = QGridLayout(allow)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, check in enumerate(self.allow.values()):
            check.setChecked(True)
            grid.addWidget(check, i // 2, i % 2)
        row("protect", tr("Password to open:"), self.open_password)
        row("protect", tr("Repeat password:"), self.repeat)
        row("protect", tr("Allow:"), allow)
        row("protect", tr("Permissions password:"), self.owner_password)
        row("protect", None, self._hint(tr(
            "Keep the password in a safe place: it cannot be recovered. Without a permissions password, "
            "restrictions cannot be lifted later.")))

        self.text = QLineEdit(tr("CONFIDENTIAL"))
        self.size = spin(8, 200, 60, " pt", tr("Size:"))
        self.angle = spin(-90, 90, 45, "°", tr("Angle:"))
        self.opacity = spin(5, 100, 30, " %", tr("Opacity:"))
        self.color = ColorButton(QColor(150, 150, 150))
        self.color.setAccessibleName(tr("Choose color"))
        self.color.setAutoDefault(False)
        self.behind = QCheckBox(tr("Place behind the page content"))
        row("watermark", tr("Text:"), self.text)
        row("watermark", tr("Size:"), box(self.size, tr("Angle:"), self.angle, tr("Opacity:"), self.opacity))
        row("watermark", tr("Color:"), box(self.color, self.behind))
        row("watermark", None, self._hint(tr("The text is shrunk if it does not fit on a page.")))

        self.fmt = QComboBox()
        self.fmt.addItem("PNG", "png")
        self.fmt.addItem("JPEG", "jpg")
        self.dpi = QComboBox()
        for dpi in (72, 96, 150, 200, 300, 600):
            self.dpi.addItem(f"{dpi} dpi", dpi)
        self.dpi.setCurrentIndex(2)
        row("images", tr("Format:"), self.fmt)
        row("images", tr("Resolution:"), self.dpi)
        row("images", None, self._hint(tr("The images of each PDF go into their own folder.")))

        self.sheets = QComboBox()
        self.sheets.addItem(tr("One sheet for each table"), False)
        self.sheets.addItem(tr("One sheet for each page"), True)
        row("excel", tr("Sheets:"), self.sheets)
        row("excel", None, self._hint(tr("PDFs without a table are reported as failed.")))
        row("word", None, self._hint(tr("Scanned pages are put into the document as pictures; their text cannot be "
                                        "edited.")))

        self.output = QLineEdit()
        self.output.textEdited.connect(lambda _t: setattr(self, "_output_chosen", True))
        self.choose_button = self._button(tr("Choose…"), self._choose_output)
        output = QWidget()
        lay = QHBoxLayout(output)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.output, 1)
        lay.addWidget(self.choose_button)
        self.output.setAccessibleName(tr("Output folder:"))
        form.addRow(tr("Output folder:"), output)
        form.addRow(self._hint(tr("The original files are not changed; existing files are never overwritten.")))
        self.action.currentIndexChanged.connect(lambda _i: self._show_action())
        return form

    def _show_action(self):
        for action, widget in self._rows:
            self.options.setRowVisible(widget, action == self.action.currentData())

    def _restyle(self):
        t = theme.current()
        self.files.header().setStyleSheet(
            f"QHeaderView::section {{ background: {t.panel}; color: {t.muted}; border: none;"
            f" border-bottom: 1px solid {t.line}; padding: 5px 4px; }}")
        for label in self._muted:
            label.setStyleSheet(f"color: {t.muted};")
        self._line.setStyleSheet(f"color: {t.line};")
        for button, name in ((self.add_files_button, "file"), (self.add_folder_button, "open"),
                             (self.remove_button, "trash"), (self.open_button, "open")):
            button.setIcon(icons.icon(name))
        for item in self._items():
            state = item.data(1, _STATE)
            if state:
                item.setIcon(1, _status_icon(state))

    # ---- files -------------------------------------------------------------

    def _items(self) -> list[QTreeWidgetItem]:
        return [self.files.topLevelItem(i) for i in range(self.files.topLevelItemCount())]

    def paths(self) -> list[str]:
        return [item.data(0, _PATH) for item in self._items()]

    def add_paths(self, paths: list[str]):
        """Add PDF files, and the PDFs inside folders."""
        if self.running:
            return
        known = {os.path.normcase(os.path.realpath(p)) for p in self.paths()}
        empty_folder = False
        for path in paths:
            if os.path.isdir(path):
                skip = (self.output.text().strip(), os.path.join(path, tr("Leafpen output")))
                found = find_pdfs(path, self.subfolders.isChecked(), skip)
                empty_folder = empty_folder or not found
            else:
                found = [path] if path.lower().endswith(".pdf") else []
            for file in found:
                file = os.path.abspath(file)
                key = os.path.normcase(os.path.realpath(file))
                if key not in known:
                    known.add(key)
                    item = QTreeWidgetItem([os.path.basename(file), ""])
                    item.setData(0, _PATH, file)
                    item.setToolTip(0, file)
                    self.files.addTopLevelItem(item)
        self._default_output()
        self.files.viewport().update()
        if empty_folder:
            self._say(tr("No PDF files were found in the folder."))
        elif self.status.text():
            self._say("")

    def _default_output(self):
        if self._output_chosen:
            return
        paths = self.paths()
        self.output.setText(os.path.join(os.path.dirname(paths[0]), tr("Leafpen output")) if paths else "")

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Add files"), self.start_dir, tr("PDF documents (*.pdf)"))
        if paths:
            self.start_dir = os.path.dirname(paths[0])
            self.add_paths(paths)

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Add folder"), self.start_dir)
        if folder:
            self.start_dir = folder
            self.add_paths([os.path.normpath(folder)])

    def _remove(self):
        if self.running:
            return
        for item in self.files.selectedItems():
            self.files.takeTopLevelItem(self.files.indexOfTopLevelItem(item))
        self._default_output()
        self.files.viewport().update()

    def _choose_output(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Output folder"), self.output.text() or self.start_dir)
        if folder:
            self.output.setText(os.path.normpath(folder))
            self._output_chosen = True

    def dragEnterEvent(self, e):
        if not self.running and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([os.path.normpath(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()

    # ---- run ---------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._run is not None and not self._run.finished

    def _job(self) -> BatchJob:
        output = self.output.text().strip()
        return BatchJob(
            self.paths(), os.path.normpath(output) if output else "", self.action.currentData(),
            level=self.level.currentData(), open_password=self.open_password.text(),
            owner_password=self.owner_password.text(),
            allow={key for key, check in self.allow.items() if check.isChecked()},
            text=self.text.text(), size=self.size.value(), angle=self.angle.value(),
            opacity=self.opacity.value() / 100, color=rgb(self.color.color), behind=self.behind.isChecked(),
            fmt=self.fmt.currentData(), dpi=self.dpi.currentData(),
            per_page=self.sheets.currentData(), language=i18n.language())

    def _problem(self, job: BatchJob) -> tuple[str, QWidget] | None:
        """What stops the start, and the field to fix it in."""
        if not job.files:
            return tr("Add at least one PDF file."), self.add_files_button
        if job.action == "protect":
            if job.open_password != self.repeat.text():
                return tr("The passwords do not match."), self.repeat
            if not job.open_password and len(job.allow) == len(self.allow):
                return (tr("Set a password to open the file, or turn off at least one permission."),
                        self.open_password)
        if job.action == "watermark" and not job.text.strip():
            return tr("Enter the watermark text."), self.text
        return None

    def start(self):
        if self.running:
            return
        job = self._job()
        problem = self._problem(job)
        if problem:
            warn(self, problem[0])
            problem[1].setFocus()
            return
        run = BatchRun(job)
        try:
            run.start()
        except PdfError as e:
            warn(self, str(e))
            self.output.setFocus()
            return
        self._run, self._output = run, job.output_dir
        for item in self._items():
            self._set_state(item, "waiting", tr("Waiting"))
        self.progress.setRange(0, len(job.files))
        self.progress.setValue(0)
        self.progress.show()
        self._set_running(True)
        self._say(tr("Working: {done} of {total}", done=0, total=len(job.files)))
        self._timer.start()

    def _set_running(self, running: bool):
        for widget in (self.options_box, self.add_files_button, self.add_folder_button, self.subfolders,
                       self.remove_button):
            widget.setEnabled(not running)
        self.start_button.setEnabled(not running)
        self.close_button.setText(tr("Cancel") if running else tr("Close"))
        self.open_button.setVisible(not running and bool(self._output))
        if running:
            self.close_button.setFocus()

    def _set_state(self, item: QTreeWidgetItem, state: str, text: str):
        item.setData(1, _STATE, state)
        item.setText(1, text)
        item.setToolTip(1, text)
        item.setIcon(1, _status_icon(state))

    def _result_text(self, result: FileResult) -> str:
        if result.status == "cancelled":
            return tr("Cancelled")
        if result.status == "failed":
            return tr("Failed: {reason}", reason=result.message)
        parts = [tr("Done")]
        if result.before is not None:
            parts.append(f"{_size(result.before)} → {_size(result.after)}")
        if result.message:
            parts.append(result.message)
        return " · ".join(parts)

    def _poll(self):
        run = self._run
        if run is None:
            return
        for event in run.poll():
            item = self.files.topLevelItem(event.index)
            if event.kind == "started":
                self._set_state(item, "working", tr("Working…"))
            else:
                self._set_state(item, event.result.status, self._result_text(event.result))
            self.files.scrollToItem(item)
        self.files.scheduleDelayedItemsLayout()
        done = sum(r is not None for r in run.results)
        self.progress.setValue(done)
        if run.finished:
            self._finished()
        else:
            self._say(tr("Working: {done} of {total}", done=done, total=len(run.results)))

    def _finished(self):
        self._timer.stop()
        statuses = [r.status for r in self._run.results if r is not None]
        counts = {"done": statuses.count("ok"), "failed": statuses.count("failed"),
                  "cancelled": statuses.count("cancelled")}
        if counts["cancelled"]:
            self._say(tr("{done} done, {failed} failed, {cancelled} cancelled", **counts))
        else:
            self._say(tr("{done} done, {failed} failed", done=counts["done"], failed=counts["failed"]))
        self._set_running(False)
        self.close_button.setFocus()
        failed = next((i for i, r in enumerate(self._run.results) if r and r.status == "failed"), None)
        if failed is not None:
            self.files.doItemsLayout()
            self.files.scrollToItem(self.files.topLevelItem(failed))

    def _say(self, text: str):
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def cancel(self):
        """Stop the running batch; finished files stay."""
        if self.running:
            self._run.cancel()
            self._poll()

    def open_folder(self, path: str):
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    # ---- closing -----------------------------------------------------------

    def _close_or_cancel(self):
        if self.running:
            self.cancel()
        else:
            self.reject()

    def _confirm_stop(self) -> bool:
        answer = QMessageBox.question(
            self, APP_NAME, tr("Files are still being processed. Stop and close?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def _stop(self):
        self._timer.stop()
        if self._run is not None:
            self._run.close()

    def reject(self):  # Esc, the Close button and the window's X
        if self.running and not self._confirm_stop():
            return
        self.cancel()
        self._timer.stop()
        for edit in (self.open_password, self.repeat, self.owner_password):
            edit.clear()
        super().reject()
