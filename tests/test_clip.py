import io
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageSequence, ImageStat

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from leafpen.core import clipgif  # noqa: E402
from leafpen.core.clipgif import Frame  # noqa: E402
from leafpen.ui import clip  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _wait(condition, timeout=10.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.005)


def _scene(i, size=(200, 120)) -> Image.Image:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((10 + 8 * i, 30, 40 + 8 * i, 60), fill=(34, 197, 94))
    draw.rectangle((0, 90, size[0], size[1]), fill=(28, 10, 56))
    return image


def _decode(data):
    gif = Image.open(io.BytesIO(data))
    pictures, durations = [], []
    for frame in ImageSequence.Iterator(gif):
        durations.append(frame.info["duration"])
        pictures.append(frame.convert("RGB"))
    return gif, pictures, durations


def _difference(a, b) -> float:
    return max(ImageStat.Stat(ImageChops.difference(a, b)).mean)


# ---- encoder --------------------------------------------------------------

def test_timing_keeps_the_speed_and_holds_the_end():
    delays = clipgif.timing([64] * 50)
    assert all(d % 10 == 0 and d >= 20 for d in delays)
    assert sum(delays[:-1]) == pytest.approx(64 * 49, abs=10)
    assert delays[-1] == clipgif.HOLD_MS
    short = clipgif.timing([5, 5, 5, 5, 5, 100])
    assert all(d == 0 or d >= 20 for d in short)


def test_gif_loops_and_delta_frames_decode_to_the_pictures():
    frames = [Frame(_scene(i)) for i in range(8)]
    seen = []
    data = clipgif.encode_gif(frames, [60] * 8, progress=seen.append)
    gif, pictures, durations = _decode(data)
    assert gif.info["loop"] == 0
    assert len(pictures) == 8 and durations == [60] * 7 + [clipgif.HOLD_MS]
    for i, picture in enumerate(pictures):
        assert _difference(picture, _scene(i)) < 4
    assert pictures[5].getpixel((150, 5)) == (255, 255, 255)  # paper stays white
    assert seen == sorted(seen) and seen[-1] == 1


def test_still_pictures_are_merged():
    frames = [Frame(_scene(0))] * 5 + [Frame(_scene(1))]
    _gif, pictures, durations = _decode(clipgif.encode_gif(iter(frames), [100] * 6))
    assert len(pictures) == 2 and durations == [500, clipgif.HOLD_MS]


def test_small_vivid_colors_survive():
    image = Image.linear_gradient("L").resize((300, 200)).convert("RGB")
    ImageDraw.Draw(image).rectangle((100, 100, 103, 103), fill=(0, 255, 210))
    r, g, b = _decode(clipgif.encode_gif([Frame(image)], [60]))[1][0].getpixel((101, 101))
    assert r < 40 and g > 225 and b > 180


def test_too_large_a_file_gets_fewer_frames_and_then_gets_smaller():
    noise = [Frame(Image.effect_noise((800, 400), 90).convert("RGB")) for _ in range(8)]
    full = clipgif.encode_gif(noise, [60] * 8)
    assert Image.open(io.BytesIO(full)).size == (720, 360)
    limit = len(full) // 4
    data = clipgif.encode_gif(noise, [60] * 8, target_bytes=limit)
    gif, pictures, durations = _decode(data)
    assert len(data) <= limit
    assert len(pictures) < 8 and gif.width < 720
    assert sum(durations) >= 60 * 7


def test_cancelling_stops_the_encoder():
    with pytest.raises(clipgif.Cancelled):
        clipgif.encode_gif([Frame(_scene(0))], [60], cancelled=lambda: True)


def test_blur_destroys_the_text_inside_the_rects_only():
    image = Image.new("RGB", (300, 100), "white")
    draw = ImageDraw.Draw(image)
    for x in range(20, 200, 4):  # fine stripes stand for letter strokes
        draw.line((x, 20, x, 34), fill="black", width=2)
    draw.rectangle((250, 70, 280, 90), fill="red")
    out = clipgif.render_frame(Frame(image, [(20, 20, 200, 34)]), blur=True)
    inside = out.crop((30, 24, 190, 30)).convert("L")
    assert ImageStat.Stat(inside).stddev[0] < 8 < ImageStat.Stat(image.crop((30, 24, 190, 30))).stddev[0]
    assert out.crop((230, 60, 300, 100)).tobytes() == image.crop((230, 60, 300, 100)).tobytes()
    assert clipgif.render_frame(Frame(image, [(20, 20, 200, 34)])).tobytes() == image.tobytes()


def test_logo_goes_to_the_lower_right_corner(app):
    logo = clip.logo_image()
    assert logo.height == clip.LOGO_HEIGHT and logo.mode == "RGBA"
    for background in ("white", (20, 10, 40)):
        image = Image.new("RGB", (720, 400), background)
        out = clipgif.render_frame(Frame(image), logo=logo)
        box = ImageChops.difference(out, image).getbbox()
        assert box[2] == 710 and box[3] == 390 and box[0] > 560 and box[1] > 360


# ---- recorder -------------------------------------------------------------

def _qimage(color="#ffffff", size=(400, 300), ratio=1.0) -> QImage:
    image = QImage(round(size[0] * ratio), round(size[1] * ratio), QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(ratio)
    image.fill(QColor(color))
    return image


def _shot(t, data=None):
    return clip._Shot(t, data or str(t).encode(), b"")


def test_ring_drops_old_pictures_by_time():
    ring = clip._Ring(10, 10 ** 9)
    for i in range(300):
        ring.add(_shot(i * 0.06))
    frames = ring.snapshot()
    assert ring.seconds == 10
    assert frames.seconds == pytest.approx(10.06, abs=0.01)
    assert frames.durations[1] == pytest.approx(60)


def test_ring_drops_old_pictures_by_size():
    ring = clip._Ring(10, 1000)
    for i in range(50):
        ring.add(_shot(i * 0.06, bytes([i]) * 100))
    assert len(ring.shots) == 10 and ring.bytes == 1000
    assert ring.shots[-1].data == bytes([49]) * 100


def test_a_still_view_is_stored_once_but_keeps_its_time():
    ring = clip._Ring(10, 10 ** 9)
    for i in range(20):
        ring.add(_shot(i * 0.1, b"same"))
    frames = ring.snapshot()
    assert len(frames) == 1 and frames.seconds == pytest.approx(1.96)


def test_tail_takes_the_last_seconds():
    frames = clip.ClipFrames([_shot(float(i)) for i in range(8)], (4, 2), 8.0)
    assert len(frames.tail(3)) == 3 and frames.tail(3).seconds == 3
    assert frames.tail(3, skip=1.5).durations == pytest.approx([500, 1000])
    assert frames.tail(99).seconds == 8


@pytest.fixture
def recorder(app):
    r = clip.ClipRecorder()
    yield r
    r.shutdown()


def test_recording_scales_and_keeps_text_boxes(recorder):
    colors = iter(["#ff0000", "#00ff00", "#0000ff"] * 100)
    recorder.start(lambda: _qimage(next(colors), (1000, 500), 1.5), lambda: [QRectF(100, 50, 200, 20)])
    assert recorder.recording
    _wait(lambda: len(recorder.frames()) >= 4)
    recorder.stop()
    assert not recorder.recording and recorder.has_clip
    frames = recorder.frames()
    assert frames.size == (720, 360)
    frame = frames[0]
    assert frame.image.getpixel((5, 5)) == (255, 0, 0)
    assert frame.rects == [(72, 36, 216, 51)]  # logical pixels of the view -> pixels of the clip
    assert all(20 <= d < 500 for d in frames.durations)
    kept = len(frames)
    QApplication.processEvents()
    assert len(recorder.frames()) == kept
    recorder.clear()
    assert not recorder.has_clip and recorder.seconds == 0


def test_a_resized_view_is_letterboxed(recorder):
    size = [(400, 300)]
    recorder.start(lambda: _qimage("#ff0000", size[0]), lambda: [QRectF(0, 0, 100, 100)])
    _wait(lambda: recorder.has_clip)
    size[0] = (300, 600)
    _wait(lambda: len(recorder.frames()) >= 2)
    recorder.stop()
    frames = recorder.frames()
    last = frames[len(frames) - 1]
    assert last.image.size == (400, 300)
    assert last.rects == [(125, 0, 175, 50)]


def test_a_slow_worker_makes_the_recorder_skip(recorder, monkeypatch):
    pack = clip._pack
    monkeypatch.setattr(clip, "_pack", lambda *a: (time.sleep(0.4), pack(*a)))
    recorder.start(_qimage, list)
    _wait(lambda: recorder.skipped >= 3)
    assert len(recorder._worker._jobs) <= clip._Worker.MAX_PENDING
    recorder.stop()


def test_a_broken_source_stops_the_recording(recorder, capsys):
    def source():
        raise RuntimeError("view is gone")
    recorder.start(source, list)
    assert not recorder.recording and not recorder.has_clip


def test_the_thread_ends_on_shutdown_and_deletion(app):
    for end in (lambda r: r.shutdown(), shiboken6.delete):
        r = clip.ClipRecorder()
        r.start(_qimage, list)
        thread = r._worker.thread
        end(r)
        assert not thread.is_alive()


# ---- widgets --------------------------------------------------------------

def _frames(seconds=7.0, step=0.5):
    shots = []
    for i in range(round(seconds / step)):
        image = _scene(i % 10, (200, 120))
        shots.append(clip._Shot(i * step, clip.zlib.compress(image.tobytes(), 1), b""))
    return clip.ClipFrames(shots, (200, 120), seconds)


def test_badge_shows_while_recording(recorder):
    host = QWidget()
    host.resize(600, 400)
    host.show()
    badge = clip.RecordingBadge(host, recorder)
    assert not badge.isVisible()
    recorder.start(_qimage, list)
    assert badge.isVisible() and badge.pos().x() < 20
    assert badge.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    badge.set_manual(True)
    assert not badge.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    stopped = []
    badge.stopRequested.connect(lambda: stopped.append(True))
    badge._stop.click()
    assert stopped
    recorder.stop()
    assert not badge.isVisible()


def test_offer_sits_at_the_bottom_and_reports_the_answer(app):
    host = QWidget()
    host.resize(900, 600)
    host.show()
    offer = clip.ClipOffer(host)
    answers = []
    offer.accepted.connect(lambda: answers.append("yes"))
    offer.dismissed.connect(lambda: answers.append("no"))
    offer.offer(_frames())
    assert offer.isVisible() and offer._timer.isActive()
    assert QApplication.focusWidget() is None or not offer.isAncestorOf(QApplication.focusWidget())
    _wait(lambda: offer.graphicsEffect() is None)
    assert abs(offer.geometry().center().x() - 450) <= 1 and offer.geometry().bottom() > 550
    offer._save.click()
    assert answers == ["yes"] and not offer.isVisible()
    offer.offer(_frames())
    offer._expire()
    assert answers == ["yes", "no"] and not offer.isVisible()
    host.resize(380, 500)
    offer.offer(_frames())
    assert offer.width() <= 380
    offer._close.click()
    assert answers[-1] == "no"


@pytest.fixture
def dialog(app, tmp_path):
    d = clip.ClipDialog(None, _frames(), str(tmp_path), "report")
    d.show()
    yield d
    d.reject()


def test_only_available_lengths_are_offered(dialog):
    assert sorted(dialog.lengths.id(b) for b in dialog.lengths.buttons()) == [3, 5, 7]
    assert dialog.seconds == 7 and dialog.blur is False
    dialog.lengths.button(3).click()
    assert dialog.seconds == 3 and dialog.clip().seconds == pytest.approx(3)
    dialog.trim.setValue(10)
    assert dialog.clip().seconds == pytest.approx(2)
    dialog.blur_box.setChecked(True)
    assert dialog.blur is True and dialog.preview.blur


def test_save_writes_the_gif(dialog, tmp_path, monkeypatch):
    asked = []

    def choose(_parent, _title, suggested, _filter):
        asked.append(suggested)
        return str(tmp_path / "mine"), ""

    monkeypatch.setattr(clip.QFileDialog, "getSaveFileName", choose)
    dialog.save_button.click()
    assert dialog.pages.currentIndex() == 1
    _wait(lambda: dialog.pages.currentIndex() == 2)
    assert asked == [os.path.join(str(tmp_path), "report.gif")]
    path = tmp_path / "mine.gif"
    assert Image.open(path).n_frames > 1
    assert "mine.gif" in dialog.done_label.text()
    dialog.copy_button.click()
    assert QApplication.clipboard().mimeData().urls()[0].toLocalFile() == path.as_posix()


def test_a_copied_file_does_not_crash_the_app_at_the_end(tmp_path):
    script = """if True:
        import sys
        from PySide6.QtWidgets import QApplication
        from leafpen.ui import clip
        app = QApplication([])
        assert app.platformName() == "offscreen"  # not the clipboard of whoever runs the tests
        dialog = clip.ClipDialog.__new__(clip.ClipDialog)
        dialog.saved_path = sys.argv[1]
        dialog.copy_button = type("Button", (), {"setText": lambda *_: None})()
        dialog._copy()
        assert app.clipboard().mimeData().urls()[0].toLocalFile() == sys.argv[1].replace("\\\\", "/")
    """
    path = tmp_path / "a.gif"
    path.write_bytes(b"GIF")
    run = subprocess.run([sys.executable, "-c", script, str(path)], capture_output=True, text=True,
                         env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                         cwd=Path(__file__).resolve().parents[1])
    assert run.returncode == 0, run.stderr


@pytest.mark.parametrize("stop", ["cancel", "close"])
def test_cancel_and_close_leave_no_file(dialog, tmp_path, monkeypatch, stop):
    def slow(*_args, cancelled, **_kwargs):
        while not cancelled():
            time.sleep(0.005)
        raise clipgif.Cancelled

    monkeypatch.setattr(clip.clipgif, "encode_gif", slow)
    monkeypatch.setattr(clip.QFileDialog, "getSaveFileName", lambda *_a: (str(tmp_path / "a.gif"), ""))
    dialog.save_button.click()
    thread = dialog._job.thread
    dialog.cancel_button.click() if stop == "cancel" else dialog.reject()
    thread.join(5)
    assert not thread.is_alive() and not (tmp_path / "a.gif").exists()
    assert dialog._job is None
    if stop == "cancel":
        assert dialog.pages.currentIndex() == 0 and dialog.blur_box.isEnabled()


def test_a_failed_save_is_reported(dialog, tmp_path, monkeypatch, capsys):
    warnings = []
    monkeypatch.setattr(clip, "warn", lambda _parent, text: warnings.append(text))
    monkeypatch.setattr(clip.QFileDialog, "getSaveFileName",
                        lambda *_a: (str(tmp_path / "missing" / "a.gif"), ""))
    dialog.save_button.click()
    _wait(lambda: warnings)
    assert dialog.pages.currentIndex() == 0 and dialog.save_button.isEnabled()
