"""The playful side of the app: gravity, invisible ink, your handwriting and clips.

`FunModes` owns the actions and whatever is running. It reaches the document and the page view only through
its window (`window.doc`, `window.view`), so it always works on the active one; every running mode ends when
that document changes or is replaced.
"""
from __future__ import annotations

import json
import math

import pymupdf
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QAction, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QMenu, QMessageBox, QToolButton, QVBoxLayout,
                               QWidget)

from .. import APP_NAME
from ..core.handwriting import Hand
from ..i18n import tr
from . import celebration, clip, dialogs, gravity, handwriting, theme, uv_torch
from .page_view import Tool

_MIN_CLIP_S = 1.5  # a shorter clip is not worth offering


class FunModes(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.gravity: gravity.GravityOverlay | None = None
        self.torch: uv_torch.TorchOverlay | None = None
        self.torch_bar: uv_torch.TorchBar | None = None
        self.writer: handwriting.HandWriter | None = None
        self.badge: clip.RecordingBadge | None = None
        self.offer: clip.ClipOffer | None = None
        self.recorder = clip.ClipRecorder(self)
        self.panel: FunPanel | None = None
        self._doc = None  # the document the running mode and the ink password belong to
        self._own_edit = False
        self._manual = False  # the user started the recording
        self._ink_password: str | None = None
        self._areas: dict[tuple, list] = {}
        self._build_actions()

    # ---- actions -----------------------------------------------------------------

    def _build_actions(self):
        action = self.window._action
        self.act_gravity = action(tr("Gravity: let the letters fall"), self.toggle_gravity, "G", "gravity",
                                  tr("All letters on the page fall down. Press G again to put them back."))
        self.act_torch = action(tr("Invisible ink and UV torch"), self.toggle_torch, "U", "torch",
                                tr("Leave a hidden message on the page and find it with a UV light"))
        self.act_hand = action(tr("My handwriting…"), self.edit_hand, None, "handwriting",
                               tr("Write each letter once, and Leafpen writes any text in your handwriting"))
        self.act_clip = action(tr("Save clip…"), self.save_clip, "Ctrl+Shift+G", "clip",
                               tr("Save the last seconds as a GIF. If nothing was recorded, start recording now."))
        self.act_record = action(tr("Record the page view"), self.toggle_recording)
        self.act_record.setCheckable(True)
        self.act_remove_ink = action(tr("Remove all invisible ink…"), self.remove_ink)
        self.act_panel = action(tr("Fun"), self.show_panel, None, "fun", tr("Gravity, UV torch, your handwriting…"))
        self.window.tool_actions[Tool.HANDWRITING].triggered.connect(self._pick_hand)
        self.doc_actions = [self.act_gravity, self.act_torch, self.act_clip, self.act_record, self.act_remove_ink]

    def fill_menu(self, menu: QMenu):
        menu.addActions([self.act_gravity, self.act_torch])
        menu.addSeparator()
        menu.addActions([self.window.tool_actions[Tool.HANDWRITING], self.act_hand])
        menu.addSeparator()
        menu.addActions([self.act_clip, self.act_record])
        menu.addSeparator()
        menu.addAction(self.act_remove_ink)

    def ink_button(self) -> QToolButton:
        """The discreet sign in the status bar of a document with invisible ink."""
        self._ink_btn = QToolButton()
        self.window._set_icon(self._ink_btn, "torch")
        self._ink_btn.setText(tr("Invisible ink"))
        self._ink_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._ink_btn.setAutoRaise(True)
        self._ink_btn.setToolTip(tr("This PDF contains invisible ink. Click to see it in UV light (U)."))
        self._ink_btn.clicked.connect(self.act_torch.trigger)
        self._ink_btn.hide()
        return self._ink_btn

    def show_panel(self):
        self.panel = FunPanel(self)
        self.panel.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        button = self.window.tools_bar.widgetForAction(self.act_panel)
        self.panel.popup_below(button if button is not None and button.isVisible() else self.window.tools_bar)

    # ---- what the window tells us --------------------------------------------------

    def refresh(self):
        """The window updated its state; the active document may be another one."""
        doc = self.window.doc
        if doc is not self._doc:
            self.stop()
            self._forget_clip()
            self._doc, self._ink_password = doc, None
        has_ink = doc is not None and bool(doc.ink_pages())
        self._ink_btn.setVisible(has_ink)
        self.act_remove_ink.setEnabled(has_ink)

    def document_opened(self):
        """Tell about hidden content once, without getting in the way."""
        if self.window.doc and self.window.doc.ink_pages():
            self.window.statusBar().showMessage(
                tr("This PDF contains invisible ink. Press U to look at it in UV light."), 8000)

    def document_changed(self):
        if not self._own_edit:
            self.stop()

    def leave(self) -> bool:
        """End a running mode the nice way. True if there was one (Esc and Ctrl+Z then do nothing else)."""
        if self.gravity is not None:
            self.gravity.put_back()
        elif self.torch is not None and not self._own_edit:
            self.torch.switch_off()
        elif self.writer is not None:
            self.writer.finish()
        else:
            return False
        return True

    def stop(self):
        """End every running mode at once. A recording the user started goes on."""
        for mode in (self.gravity, self.torch):
            if mode is not None:
                mode.end()
        if self.writer is not None:
            self.writer.finish()
        if self.recorder.recording and not self._manual:
            self._stop_recording(offer=False)

    def shutdown(self):
        self.stop()
        self._forget_clip()
        self.recorder.shutdown()

    def _may_move(self) -> bool:
        """With the animation effects of Windows switched off, ask before things start flying around."""
        settings = self.window.settings
        if celebration.animations_enabled() or str(settings.value("fun_motion", "false")) == "true":
            return True
        answer = QMessageBox.question(
            self.window, APP_NAME, tr("Animation effects are switched off in Windows, and this is one big animation "
                                      "with a lot of movement. Play it anyway?"))
        if answer != QMessageBox.StandardButton.Yes:
            return False
        settings.setValue("fun_motion", "true")
        return True

    def _begin(self) -> bool:
        """Get the page view ready for a mode. False if there is no document."""
        if self.window.doc is None:
            return False
        self.window.view.finish_inline(commit=True)
        self.stop()
        self._doc = self.window.doc
        return True

    # ---- gravity -------------------------------------------------------------------

    def toggle_gravity(self):
        if self.gravity is not None:
            if self.gravity.state == "back":
                self.gravity.drop_again()
            else:
                self.gravity.put_back()
            return
        if not self._begin() or not self._may_move():
            return
        window = self.window
        window._set_tool(Tool.BROWSE)
        try:
            self.gravity = gravity.start(window.view, window.doc)
        except (RuntimeError, ValueError):  # a page MuPDF cannot take apart: nothing to play with
            self.gravity = None
        if self.gravity is None:
            window.statusBar().showMessage(tr("There are no letters here that could fall. (On scanned pages the text "
                                              "is part of a picture.)"), 7000)
            return
        self.gravity.finished.connect(self._gravity_finished)
        window.statusBar().showMessage(tr("Gravity is on. G, Esc or Ctrl+Z puts every letter back. The document is "
                                          "not changed."))
        self._start_recording(self.gravity.picture, self._readable_areas)

    def _gravity_finished(self):
        self.gravity = None
        self._mode_finished()


    def _mode_finished(self, offer: bool = True):
        self.window.statusBar().clearMessage()
        if not self._manual:
            self._stop_recording(offer)
        self.window.view.setFocus()

    # ---- invisible ink -------------------------------------------------------------

    def toggle_torch(self):
        if self.torch is not None:
            self.torch.switch_off()
            return
        if not self._begin():
            return
        window, view = self.window, self.window.view
        window._set_tool(Tool.BROWSE)
        motion = celebration.animations_enabled() or str(window.settings.value("fun_motion", "false")) == "true"
        self.torch = uv_torch.TorchOverlay(view, self._ink_on, motion)
        self.torch.written.connect(self._write_ink)
        self.torch.erased.connect(self._erase_ink)
        self.torch.undoRequested.connect(self._undo_ink)
        self.torch.finished.connect(self._torch_finished)
        bar = self.torch_bar = uv_torch.TorchBar(view)
        bar.toolChosen.connect(self._torch_tool)
        bar.sizeChosen.connect(self._ink_size)
        bar.lockRequested.connect(self._ink_lock)
        bar.closeRequested.connect(self.torch.switch_off)
        view.currentPageChanged.connect(self._show_ink_state)
        self._show_ink_state()
        self._ink_size(24.0)
        self.torch.hint = self._torch_hint()
        self.torch.show()
        self.torch.raise_()
        self.torch.setFocus(Qt.FocusReason.OtherFocusReason)
        bar.show()
        window.statusBar().showMessage(tr("UV torch: move the light over the page. Esc switches it off."))
        self._start_recording(self.torch.picture, self._readable_areas)

    def _torch_hint(self) -> str:
        pages = self.window.doc.ink_pages()
        if not pages:
            return tr("Nothing is hidden here yet. Choose Write or Draw and leave a message.")
        if self.window.view.current_page() in pages:
            return tr("Something is hidden on this page. Move the light over it.")
        return tr("Something is hidden on page {page}.", page=pages[0] + 1)

    def _torch_finished(self):
        self.window.view.currentPageChanged.disconnect(self._show_ink_state)
        self.torch = None
        self.torch_bar.hide()
        self.torch_bar.deleteLater()
        self.torch_bar = None
        self._mode_finished()

    def _torch_tool(self, tool: str):
        self.torch.set_tool(tool)
        self.torch.setFocus()

    def _ink_size(self, size: float):
        self.torch.size_pt = size * self.window.doc.text_scale(self.window.view.current_page())

    def _ink_on(self, pno: int) -> list:
        return self.window.doc.ink_items(pno, self._ink_password)[0]

    def _show_ink_state(self, *_):
        if self.torch_bar is None:
            return
        pno = self.window.view.current_page()
        closed = self.window.doc.ink_items(pno, self._ink_password)[1] if pno in self.window.doc.ink_pages() else 0
        self.torch_bar.set_state(protected=self._ink_password is not None, locked=closed > 0)

    def _edit_ink(self, edit, pages: list[int]):
        """Change the ink without ending the torch, as other changes of the document do."""
        self._own_edit = True
        try:
            self.window._run(edit, pages)
        finally:
            self._own_edit = False
        if self.torch is not None:
            self.torch.hint = ""
            self.torch.refresh()
            self._show_ink_state()

    def _write_ink(self, pno: int, item):
        self._edit_ink(lambda: self.window.doc.add_ink_items(pno, [item], self._ink_password), [pno])

    def _erase_ink(self, pno: int, index: int):
        self._edit_ink(lambda: self.window.doc.remove_ink_item(pno, index, self._ink_password), [pno])

    def _undo_ink(self):
        self._own_edit = True
        try:
            self.window.undo()
        finally:
            self._own_edit = False
        if self.torch is not None:
            self.torch.refresh()
            self._show_ink_state()

    def _ink_lock(self):
        """Unlock the ink of this page, or choose (or give up) the password for new ink."""
        window = self.window
        locked = window.doc.ink_items(window.view.current_page(), self._ink_password)[1] > 0
        if self._ink_password is not None and not locked:
            answer = QMessageBox.question(window, APP_NAME, tr("Write without a password from now on? What is already "
                                                               "protected stays protected."))
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._ink_password = None
        else:
            dialog = uv_torch.InkPasswordDialog(window, locked, window.doc.ink_password_opens)
            if not dialog.exec():
                return
            self._ink_password = dialog.password()
        if self.torch is not None:
            self.torch.refresh()
            self.torch.setFocus()
            self._show_ink_state()

    def remove_ink(self):
        doc = self.window.doc
        count = len(doc.ink_pages()) if doc else 0
        if count and QMessageBox.question(
                self.window, APP_NAME, tr("Remove all invisible ink from this document, also what is protected with a "
                                          "password? ({count} page(s))", count=count)) == QMessageBox.StandardButton.Yes:
            if self.window._run(doc.remove_all_ink, []):
                self.window.statusBar().showMessage(tr("Invisible ink removed. Save the document to keep the result."),
                                                    7000)

    def keep_ink_in_copy(self) -> bool | None:
        """For "Reduce file size": whether the copy keeps its invisible ink; None = the user cancelled."""
        if not self.window.doc.ink_pages():
            return True
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self.window, APP_NAME, tr("This document contains invisible ink. If you want to share the smaller copy, it "
                                      "is safer without it.\n\nLeave the invisible ink out of the copy?"),
            buttons.Yes | buttons.No | buttons.Cancel, buttons.Yes)
        return None if answer == buttons.Cancel else answer == buttons.No

    # ---- handwriting -----------------------------------------------------------------

    def edit_hand(self):
        self.stop()
        handwriting.HandwritingSheet(self.window).exec()

    def _pick_hand(self):
        """The first time there is no handwriting yet: begin with the sheet."""
        if Hand.load(handwriting.hand_path()).is_empty:
            self.edit_hand()
            if Hand.load(handwriting.hand_path()).is_empty:
                self.window._set_tool(Tool.BROWSE)

    def _field_at(self, pno: int, x: float, y: float) -> pymupdf.Rect | None:
        obj = self.window.doc.object_at(pno, x, y)
        return pymupdf.Rect(obj.rect) if obj is not None and obj.kind == "widget" else None

    def write_at(self, pno: int, rect: pymupdf.Rect):
        """The handwriting tool was used: a click, a frame, or a form field to fill in."""
        window, view = self.window, self.window.view
        hand = Hand.load(handwriting.hand_path())
        if hand.is_empty:
            handwriting.HandwritingSheet(window, hand).exec()
            if hand.is_empty:
                return
        size = window.doc.page_size(pno)
        field = self._field_at(pno, (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
        drawn = rect.width >= 20 and rect.height >= 8
        scale = window.doc.text_scale(pno)
        if field is not None and not (drawn and rect.get_area() > 2 * field.get_area()):
            box, height, letter = field + (3, 1, -3, -1), max(6.0, field.height - 2), field.height * 0.62
        elif drawn:
            box, height, letter = rect, None, 20 * scale
            field = None
        else:  # a click: from here to the right margin
            box = pymupdf.Rect(rect.x0, rect.y0, max(size[0] - 24 * scale, rect.x0 + 60 * scale), size[1])
            height, letter, field = None, 20 * scale, None
        dialog = handwriting.HandwritingTextDialog(window, hand, box.width, height, view.zoom, letter,
                                                   QColor(handwriting.HandwritingTextDialog.INKS[0]),
                                                   fit=field is not None)
        try:
            options = json.loads(str(window.settings.value("handwriting", "{}")))
        except ValueError:
            options = {}
        if isinstance(options, dict):
            options["size"] = options.get("size", 20) if isinstance(options.get("size"), (int, float)) else 20
            options["size"] *= scale
            dialog.restore(options)
        accepted = dialog.exec()
        options = dialog.settings()
        options["size"] = options["size"] / scale if field is None else 20
        window.settings.setValue("handwriting", json.dumps(options))
        if accepted:
            self._write_strokes(pno, box, dialog, size, centered=field is not None)

    def _write_strokes(self, pno: int, box: pymupdf.Rect, dialog, size, centered: bool):
        window, view, written = self.window, self.window.view, dialog.written
        top = box.y0 + max(0.0, (box.height - written.height) / 2) if centered else box.y0
        if not centered:  # a click near the lower edge: move up rather than write off the page
            top = max(0.0, min(top, size[1] - written.height - 4))
        strokes = [[(x + box.x0, y + top) for x, y in stroke] for stroke in written.strokes]
        if max(x for s in strokes for x, _y in s) > size[0] or max(y for s in strokes for _x, y in s) > size[1]:
            dialogs.warn(window, tr("The text does not fit on the page. Choose a smaller size or a higher position."))
            return
        viewport = view.viewport()
        before = viewport.grab()
        color, width = dialog.color, dialog.pen_width
        if not window._run(lambda: window.doc.add_ink(pno, strokes, dialogs.rgb(color), width), [pno]):
            return
        corner = QPointF(view._pages[pno].mapTo(viewport, QPoint(0, 0)))
        shown = [[corner + QPointF(x, y) * view.zoom for x, y in stroke] for stroke in strokes]
        self.writer = handwriting.HandWriter(viewport, before, shown, view.screen_color(color), width * view.zoom)
        xs, ys = [x for s in strokes for x, _y in s], [y for s in strokes for _x, y in s]
        area = pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))
        self.writer.finished.connect(lambda: self._writer_finished(pno, area))
        self._start_recording(self.writer.frame, self._readable_areas)

    def _writer_finished(self, pno: int, area: pymupdf.Rect):
        self.writer = None
        self._mode_finished(offer=False)  # someone filling in a form does not want to be asked every time
        window = self.window
        if window.doc is self._doc and window.view.tool == Tool.HANDWRITING:
            # ready to be moved and resized
            window._set_tool(Tool.SELECT)
            inks = window.doc.annot_at_area(pno, area)
            if inks is not None:
                window.view.set_selection(inks)

    # ---- clips -------------------------------------------------------------------------

    def _start_recording(self, picture, areas, manual: bool = False):
        if self._manual:  # it records the page view with everything on it already
            return
        self._drop_offer()
        self._manual = manual
        self.badge = clip.RecordingBadge(self.window.view, self.recorder)
        self.badge.set_manual(manual)
        self.badge.stopRequested.connect(self.toggle_recording)
        self.recorder.clear()
        self.recorder.start(picture, areas)
        self.act_record.setChecked(manual)

    def _stop_recording(self, offer: bool):
        self.recorder.stop()
        self._manual = False
        self.act_record.setChecked(False)
        if self.badge is not None:
            self.badge.hide()
            self.badge.deleteLater()
            self.badge = None
        if offer and self.recorder.has_clip and self.recorder.seconds >= _MIN_CLIP_S:
            self.offer = clip.ClipOffer(self.window.view)
            self.offer.accepted.connect(self.save_clip)
            self.offer.offer(self.recorder.frames())

    def _drop_offer(self):
        if self.offer is not None:
            self.offer.hide()
            self.offer.deleteLater()
            self.offer = None

    def _forget_clip(self):
        """Pictures of a document do not outlive it."""
        if self.recorder.recording:
            self._stop_recording(offer=False)
        self._drop_offer()
        self._areas.clear()
        self.recorder.clear()

    def toggle_recording(self):
        """Start or stop recording the plain page view."""
        if self._manual:
            self._stop_recording(offer=False)
            self.save_clip()
        elif self.recorder.recording:  # a mode is being recorded already
            self.act_record.setChecked(False)
            self.save_clip()
        elif self.window.doc is not None:
            self._start_recording(lambda: self.window.view.viewport().grab().toImage(), self._readable_areas,
                                  manual=True)
            self.window.statusBar().showMessage(tr("Recording the page view. Ctrl+Shift+G stops and saves the last "
                                                   "seconds."))

    def save_clip(self):
        if self.window.doc is None:
            return
        if self._manual or not self.recorder.has_clip:
            self.toggle_recording()
            return
        self._drop_offer()
        frames, settings = self.recorder.frames(), self.window.settings
        try:
            seconds = float(settings.value("clip_seconds", 5))
        except (TypeError, ValueError):
            seconds = 5.0
        dialog = clip.ClipDialog(self.window, frames, self.window._last_dir(),
                                 tr("{base}_clip", base=self.window._base_name()), seconds=seconds,
                                 blur=str(settings.value("clip_blur", "false")) == "true")
        dialog.exec()
        settings.setValue("clip_seconds", dialog.seconds)
        settings.setValue("clip_blur", "true" if dialog.blur else "false")

    def _readable_areas(self) -> list[QRectF]:
        """Where something can be read in the page view right now, for blurring it in a clip."""
        window, view = self.window, self.window.view
        if window.doc is None:
            return []
        out, height, z = [], view.viewport().height(), view.zoom
        scattered = self.gravity.scattered_pages() if self.gravity is not None else ()
        for widget in view._pages:
            corner = widget.mapTo(view.viewport(), QPoint(0, 0))
            if corner.y() > height or corner.y() + widget.height() < 0:
                continue
            key = (widget.pno, window.doc.revision, widget.pno not in scattered)
            if key not in self._areas:
                self._areas[key] = window.doc.readable_areas(widget.pno, letters=key[2])
            for r in self._areas[key]:
                box = QRectF(corner.x() + r.x0 * z, corner.y() + r.y0 * z, r.width * z, r.height * z)
                if box.bottom() > 0 and box.top() < height:
                    out.append(box)
        return out


# ---- the panel ------------------------------------------------------------------------


class _Card(QAbstractButton):
    """A small moving scene that shows what a mode does."""

    def __init__(self, scene, title: str, text: str, key: str):
        super().__init__()
        self._scene, self._title, self._text, self._key = scene, title, text, key
        self._time = 0.0
        self.setText(title)
        self.setAccessibleName(title)
        self.setAccessibleDescription(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def sizeHint(self) -> QSize:
        return QSize(236, 174)

    def _tick(self):
        self._time += 0.033
        self.update()

    def _liven(self):
        if (self.underMouse() or self.hasFocus()) and celebration.animations_enabled():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def event(self, e):
        handled = super().event(e)
        if e.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave, QEvent.Type.Enter, QEvent.Type.Leave,
                        QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._liven()
        return handled

    def paintEvent(self, _e):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.isEnabled() and (self.underMouse() or self.hasFocus())
        p.setOpacity(1.0 if self.isEnabled() else 0.4)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(t.accent if active else t.line), 1.6 if active else 1))
        p.setBrush(QColor(t.card))
        p.drawRoundedRect(box, 12, 12)
        picture = QRectF(9, 9, self.width() - 18, 96)
        p.save()
        clip_path = QPainterPath()
        clip_path.addRoundedRect(picture, 8, 8)
        p.setClipPath(clip_path)
        self._scene(p, picture, self._time)
        p.restore()
        font = QFont(self.font())
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(t.text))
        line = QRectF(14, 112, self.width() - 28, 20)
        p.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._title)
        font.setBold(False)
        font.setPointSizeF(max(7.0, font.pointSizeF() * 0.92))
        p.setFont(font)
        p.setPen(QColor(t.muted))
        p.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._key)
        p.drawText(QRectF(14, 133, self.width() - 28, 50), Qt.TextFlag.TextWordWrap, self._text)


_PAPER, _INK = QColor("#fdfcf8"), QColor("#26332c")


def _noise(i: int, k: int = 0) -> float:
    """A fixed pseudo-random number from 0 to 1."""
    v = math.sin(i * 127.1 + k * 311.7) * 43758.5453
    return v - math.floor(v)


def _scene_gravity(p: QPainter, box: QRectF, t: float):
    p.fillRect(box, _PAPER)
    font = QFont("Georgia")
    letters = "Leafpentyourwordsfallinglikerain"
    p.setPen(_INK)
    for i, ch in enumerate(letters * 2):
        x0, y0 = box.x() + 14 + (i % 16) * 12.6, box.y() + 18 + (i // 16) * 15
        floor = box.bottom() - 5 - 7 * _noise(i, 5) - 9 * math.sin(math.pi * (i % 16) / 15)
        rest = 2.1
        cycle = (t + 1.0) % 4.4
        fall = max(0.0, cycle - 0.55 * _noise(i, 1) - 0.25)
        y = min(y0 + 150 * fall * fall, floor)
        angle = 300 * (_noise(i, 2) - 0.5) * min(1.0, (y - y0) / max(1.0, floor - y0))
        x = x0 + 16 * (_noise(i, 3) - 0.5) * min(1.0, fall)
        if cycle > rest + 1.0:  # and back
            k = gravity._ease(min(1.0, (cycle - rest - 1.0) / 0.9))
            x, y, angle = x + (x0 - x) * k, y + (y0 - y) * k, angle * (1 - k)
        font.setPixelSize(15 if i % 7 == 0 else 12)
        p.setFont(font)
        p.save()
        p.translate(x, y)
        p.rotate(angle)
        p.drawText(QRectF(-9, -9, 18, 18), Qt.AlignmentFlag.AlignCenter, ch)
        p.restore()


def _scene_torch(p: QPainter, box: QRectF, t: float):
    p.fillRect(box, QColor("#15102e"))
    light = QPointF(box.center().x() + 58 * math.sin(t * 1.1), box.center().y() + 9 * math.sin(t * 2.3))
    beam = QRadialGradient(light, 62)
    for at, color in ((0, "#a99cff"), (0.55, "#6a52ee"), (0.8, "#4a37b4"), (1, "#15102e")):
        beam.setColorAt(at, QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(beam)
    p.drawEllipse(light, 62, 62)
    font = uv_torch.ink_font(27)
    for grow, alpha in ((9, 40), (5, 80), (0, 255)):
        glow = QRadialGradient(light, 78)
        color = QColor("#d8fff2" if grow == 0 else "#1effb2")
        for at, share in ((0, 1.0), (0.6, 0.9), (1, 0.0)):
            color.setAlpha(round(alpha * share))
            glow.setColorAt(at, color)
        path = QPainterPath()
        path.addText(0, 0, font, tr("top secret"))
        size = path.boundingRect()
        path.translate(box.center().x() - size.center().x(), box.center().y() - size.center().y())
        if grow:
            p.strokePath(path, QPen(glow, grow, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                    Qt.PenJoinStyle.RoundJoin))
        else:
            p.fillPath(path, glow)


def _scene_hand(p: QPainter, box: QRectF, t: float):
    p.fillRect(box, _PAPER)
    p.setPen(QPen(QColor("#cfdbe8"), 1))
    for y in (34, 58, 82):
        p.drawLine(QPointF(box.x(), box.y() + y), QPointF(box.right(), box.y() + y))
    shown = 1.0 if t == 0 else min(1.0, (t % 3.6) / 2.2)
    points, n = [], 190
    for i in range(round(n * shown) + 1):
        s = i / n
        a = s * 15 * math.pi
        points.append(QPointF(box.x() + 20 + 172 * s + 7 * math.cos(a),
                              box.y() + 56 - (9 + 11 * abs(math.sin(s * 9))) * math.sin(a) * (1 - 0.25 * s) - 4 * s))
    pen = QPen(QColor("#1c2b5e"), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(points)
    tip = points[-1]
    p.setPen(QPen(QColor("#22302a"), 1.2))
    p.setBrush(QColor("#4ade80"))
    p.save()
    p.translate(tip)
    p.rotate(38)
    p.drawPolygon([QPointF(0, 0), QPointF(-4, -11), QPointF(-4, -46), QPointF(4, -46), QPointF(4, -11)])
    p.restore()


def _scene_clip(p: QPainter, box: QRectF, t: float):
    back = QLinearGradient(box.topLeft(), box.bottomRight())
    back.setColorAt(0, QColor("#0f3b2b"))
    back.setColorAt(1, QColor("#1c6b48"))
    p.fillRect(box, back)
    p.setPen(Qt.PenStyle.NoPen)
    step, slide = 62, (t * 34) % 62
    for k in range(-1, 5):
        x = box.x() + k * step - slide + 8
        p.setBrush(QColor("#08150f"))
        p.drawRect(QRectF(x - 4, box.y() + 16, step, 64))
        p.setBrush(_PAPER)
        p.drawRoundedRect(QRectF(x, box.y() + 26, step - 8, 44), 3, 3)
        for h in range(5):
            p.setBrush(QColor("#d9efe2"))
            p.drawRect(QRectF(x + h * 12, box.y() + 19, 6, 4))
            p.drawRect(QRectF(x + h * 12, box.y() + 73, 6, 4))
        p.setBrush(_INK)
        phase = (k + slide / step) % 4
        for i in range(7):
            fall = min(1.0, max(0.0, phase - 0.6 - 0.12 * i) / 1.4)
            p.drawEllipse(QPointF(x + 7 + i * 6.6, box.y() + 34 + 30 * fall * fall), 1.9, 1.9)
    dot = QColor("#ff4d4d")
    dot.setAlpha(255 if math.sin(t * 5) > -0.3 else 110)
    p.setBrush(dot)
    p.drawEllipse(QPointF(box.right() - 14, box.y() + 9), 4, 4)


class FunPanel(QFrame):
    """The pop-up behind the Fun button."""

    def __init__(self, fun: FunModes):
        super().__init__(fun.window, Qt.WindowType.Popup)
        self.setObjectName("funPanel")
        self.setAccessibleName(tr("Fun"))
        t = theme.current()
        self.setStyleSheet(f"#funPanel {{ background: {t.panel}; border: 1px solid {t.line}; }}")
        window = fun.window
        grid = QGridLayout()
        grid.setSpacing(8)
        self.cards: list[_Card] = []
        for i, (scene, title, text, action) in enumerate((
                (_scene_gravity, tr("Gravity"), tr("All letters fall down. Stir them, shake the window, put them "
                                                   "back."), fun.act_gravity),
                (_scene_torch, tr("Invisible ink"), tr("Hide a message on the page and find it with a UV torch."),
                 fun.act_torch),
                (_scene_hand, tr("Your handwriting"), tr("Leafpen learns your letters and writes any text like you."),
                 window.tool_actions[Tool.HANDWRITING] if window.doc else fun.act_hand),
                (_scene_clip, tr("Clip"), tr("Save the last seconds as a GIF, ready to share."), fun.act_clip))):
            card = _Card(scene, title, text, action.shortcut().toString())
            card.setEnabled(action.isEnabled())  # without a document there is nothing to play with
            card.clicked.connect(lambda _c=False, a=action: self._choose(a))
            grid.addWidget(card, i // 2, i % 2)
            self.cards.append(card)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.addLayout(grid)

    def _choose(self, action: QAction):
        self.close()
        QTimer.singleShot(0, action.trigger)  # after the pop-up is gone and the focus is back

    def popup_below(self, widget: QWidget):
        self.adjustSize()
        area = widget.screen().availableGeometry()
        corner = widget.mapToGlobal(QPoint(0, widget.height()))
        self.move(max(area.left(), min(corner.x(), area.right() + 1 - self.width())),
                  max(area.top(), min(corner.y(), area.bottom() + 1 - self.height())))
        self.show()
        self.cards[0].setFocus(Qt.FocusReason.PopupFocusReason)
