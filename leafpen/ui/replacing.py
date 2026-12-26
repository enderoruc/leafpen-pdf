"""What follows a replacement from the find bar: the next match, and what could not be replaced."""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from .. import APP_NAME
from ..core import replace
from ..i18n import tr


def next_hit(hits: list, end) -> int | None:
    """The first match after the text just written, even if that text contains the query itself."""
    page, done = end
    for i, h in enumerate(hits):
        middle = (h.rect.y0 + h.rect.y1) / 2
        if h.page > page or h.page == page and (
                middle > done.y1 or middle >= done.y0 and h.rect.x0 >= done.x1 - 0.5):
            return i
    return 0 if hits else None


def _reasons(skipped) -> list[str]:
    texts = {replace.FIT: tr("the new text does not fit on the line: {count}", count=skipped[replace.FIT]),
             replace.KIND: tr("vertical or invisible text, form fields and comments: {count}",
                              count=skipped[replace.KIND]),
             replace.MARKS: tr("the page has pending redaction marks: {count}", count=skipped[replace.MARKS]),
             replace.RISK: tr("other text on the page would change: {count}", count=skipped[replace.RISK])}
    return [text for reason, text in texts.items() if skipped[reason]]


def report(window, result: replace.Result, every: bool):
    failed = sum(result.skipped.values())
    done = tr("{count} match(es) replaced.", count=result.replaced)
    if not failed:
        window.statusBar().showMessage(done, 6000)
        return
    text = "\n".join([tr("{count} match(es) could not be replaced:", count=failed)]
                     + [f"• {reason}" for reason in _reasons(result.skipped)])
    QMessageBox.information(window, APP_NAME, f"{done}\n\n{text}" if every else text)
