"""Office files to PDF, with a pretended Office: these tests start no real one."""
import io
import os
import sys
import time
import zipfile

import pytest

from leafpen import i18n
from leafpen.core import office
from leafpen.core.document import PdfError

from .conftest import make_pdf


def docx():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
    return out.getvalue()


def locked():
    return office._COMPOUND + bytes(504) + "EncryptedPackage".encode("utf-16-le") + bytes(600)


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """Office is replaced by a small Python program; `fake(code)` sets what it does."""
    i18n.set_language("en")
    monkeypatch.setattr(office, "converter", lambda kind: "office")
    ended = []
    monkeypatch.setattr(office, "_end", lambda pid, name: ended.append((pid, name)))
    (tmp_path / "ready.pdf").write_bytes(make_pdf())

    def use(code):
        head = "import os,shutil,sys,time,base64\ne=os.environ\ndef say(t): print(t,flush=True)\n"
        monkeypatch.setattr(office, "_powershell", lambda script: [sys.executable, "-c", head + code])

    use.ended, use.pdf = ended, str(tmp_path / "ready.pdf")
    return use


def run(path, password=None, cancel_when=None):
    r = office.OfficeRun(str(path), password)
    r.start()
    end = time.monotonic() + 30
    while not r.finished:
        assert time.monotonic() < end
        r.poll()
        if cancel_when and cancel_when(r):
            r.cancel()
        time.sleep(0.02)
    r.wait_clean()
    assert not r._folder or not os.path.exists(r._folder)
    return r


def write(path, data):
    path.write_bytes(data)
    return path


def test_a_document_becomes_a_pdf(fake, tmp_path):
    fake(f"say('PID 424242')\nsay('STAGE open')\nassert open(e['LEAFPEN_IN'],'rb').read()[:2]==b'PK'\n"
         f"shutil.copy({fake.pdf!r}, e['LEAFPEN_OUT'])\nsay('DONE')")
    source = write(tmp_path / "Şirket'in $işi & \"x\".docx".replace('"', "”"), docx())
    before = source.read_bytes()
    r = run(source)
    assert r.data.startswith(b"%PDF") and not r.error
    assert source.read_bytes() == before
    assert fake.ended == [(424242, "WINWORD")]


def test_a_failing_office_is_explained(fake, tmp_path):
    fake("say('STAGE open')\nsay('ERROR '+base64.b64encode('Dosya bozuk'.encode()).decode())")
    r = run(write(tmp_path / "a.docx", docx()))
    assert r.data is None and "could not be opened" in r.error and "Dosya bozuk" in r.error
    fake("say('STAGE start')\nsys.exit(1)")
    assert "could not be started" in run(write(tmp_path / "a.xlsx", docx())).error
    fake("say('EMPTY')")
    assert "nothing to print" in run(write(tmp_path / "a.xlsx", docx())).error
    fake("say('DONE')")  # but no file
    assert run(write(tmp_path / "a.docx", docx())).error


def test_cancel_and_timeout_end_what_was_started(fake, tmp_path, monkeypatch):
    fake("say('PID 77')\nsay('STAGE open')\ntime.sleep(60)")
    r = run(write(tmp_path / "a.pptx", docx()), cancel_when=lambda r: r._stage == "open")
    assert r.cancelled and r.data is None and fake.ended == [(77, "POWERPNT")]
    assert r._process.poll() is not None
    monkeypatch.setattr(office, "TIMEOUT", 1.5)
    r = run(write(tmp_path / "a.pptx", docx()))
    assert "too long" in r.error and not r.cancelled


def test_an_office_the_user_works_in_is_left_alone(fake, tmp_path):
    fake("say('PID 78')\nsay('SHARED')\nsay('STAGE open')\ntime.sleep(60)")
    run(write(tmp_path / "a.docx", docx()), cancel_when=lambda r: r._stage == "open")
    assert fake.ended == []


def test_passwords(fake, tmp_path):
    fake(f"say('STAGE open')\nif e['LEAFPEN_PW']!='gizli': sys.exit(1)\n"
         f"shutil.copy({fake.pdf!r}, e['LEAFPEN_OUT'])\nsay('DONE')")
    source = write(tmp_path / "a.docx", locked())
    r = run(source)
    assert r.needs_password and r._process is None  # Office is not even started
    r = run(source, "yanlış")
    assert r.needs_password and "not correct" in r.error
    assert run(source, "gizli").data


@pytest.mark.parametrize("name, data", [("a.docx", b""), ("a.docx", b"PK broken"), ("a.xlsx", b"<html>"),
                                        ("a.rtf", b"hello"), ("a.odt", docx()), ("a.doc", b"MZ\x90"), ("a.ppt", b"")])
def test_damaged_files_are_refused_at_once(fake, tmp_path, name, data):
    fake("raise SystemExit")
    with pytest.raises(PdfError, match="damaged"):
        office.OfficeRun(str(write(tmp_path / name, data))).start()


def test_old_formats_with_a_password():
    word = office._COMPOUND + bytes(504) + b"\xec\xa5" + bytes(8) + b"\x00\x01" + bytes(500)
    assert office.check(word, ".doc")
    assert not office.check(word.replace(b"\x00\x01", b"\x00\x00"), ".doc")
    sheet = office._COMPOUND + bytes(504) + b"\x09\x08\x10\x00" + bytes(16)
    assert office.check(sheet + b"\x2f\x00\x02\x00" + bytes(500), ".xls")
    assert not office.check(sheet + b"\x85\x00\x02\x00" + bytes(500), ".xls")


def test_without_any_office(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "_has_office", lambda kind: False)
    monkeypatch.setattr(office, "_libreoffice", lambda: None)
    assert office.converter("word") is None
    with pytest.raises(PdfError, match="never uploads"):
        office.OfficeRun(str(write(tmp_path / "a.docx", docx()))).start()


def test_libreoffice_is_used_with_its_own_profile(fake, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(office, "converter", lambda kind: "libreoffice")
    monkeypatch.setattr(office, "_libreoffice", lambda: "soffice.exe")
    real = office.OfficeRun._run

    def start(self, command, env, program):
        seen.append(command)
        code = f"import shutil;shutil.copy({fake.pdf!r}, {self._out!r})"
        real(self, [sys.executable, "-c", code], env, program)

    monkeypatch.setattr(office.OfficeRun, "_run", start)
    r = run(write(tmp_path / "a.odt", _odt()))
    assert r.data and "--headless" in seen[0] and any("UserInstallation=file:///" in c for c in seen[0])
    with pytest.raises(PdfError, match="password"):
        office.OfficeRun(str(write(tmp_path / "b.docx", locked()))).start()


def _odt():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("META-INF/manifest.xml", "<m/>")
    return out.getvalue()


def test_the_scripts_are_safe_to_pass_on():
    for script in (*office._SCRIPTS.values(), office._LET_GO):
        assert script.isascii() and '"' not in script and len(script) < 8000
        assert script.count("{") == script.count("}")
    for word in ("AutomationSecurity = 3",):
        assert all(word in s for s in office._SCRIPTS.values())
