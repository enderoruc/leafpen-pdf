"""Word, Excel and PowerPoint files to PDF, with the Microsoft Office or LibreOffice that is installed.

Leafpen cannot draw these formats itself and never sends them anywhere. Office is driven by a small PowerShell
script, because a hanging Office then only stops that script. The rules it follows: work on a private copy of the
file, opened read-only, with macros off and links not updated; never use, change or close anything the user has
open; end only what was started here. PowerPoint needs care, since all its windows belong to one program.
"""
from __future__ import annotations

import base64
import ctypes
import io
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

from ..i18n import tr
from .document import PdfError

KINDS = {
    "word": (".docx", ".docm", ".doc", ".rtf", ".odt"),
    "excel": (".xlsx", ".xlsm", ".xlsb", ".xls", ".ods"),
    "powerpoint": (".pptx", ".pptm", ".ppt", ".ppsx", ".pps", ".odp"),
}
EXTENSIONS = tuple(e for group in KINDS.values() for e in group)
_PROGRAMS = {"word": ("Word.Application", "WINWORD"), "excel": ("Excel.Application", "EXCEL"),
             "powerpoint": ("PowerPoint.Application", "POWERPNT")}
_ZIPPED = (".docx", ".docm", ".odt", ".xlsx", ".xlsm", ".xlsb", ".ods", ".pptx", ".pptm", ".ppsx", ".odp")
_COMPOUND = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # old Office files, and new ones with a password
TIMEOUT = 300  # seconds
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# The scripts are ASCII and free of double quotes. Paths and the password come in through the environment.
_START = """
$ErrorActionPreference = 'Stop'
$src = $env:LEAFPEN_IN; $out = $env:LEAFPEN_OUT; $pw = $env:LEAFPEN_PW
function Say($t) { [Console]::Out.WriteLine($t); [Console]::Out.Flush() }
function Running { @(Get-Process '%(exe)s' -ErrorAction SilentlyContinue | ForEach-Object { $_.Id }) }
function Fail($e) {
  while ($e.InnerException) { $e = $e.InnerException }
  Say ('ERROR ' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$e.Message)))
}
$app = $null; $doc = $null; $before = Running
try {
  Say 'STAGE start'
  $app = New-Object -ComObject '%(prog)s'
  foreach ($id in (Running)) {
    if ($before -contains $id) { continue }
    $line = (Get-CimInstance Win32_Process -Filter ('ProcessId=' + $id)).CommandLine
    if ($line -match 'embedding|automation') { Say ('PID ' + $id) }
  }
"""
_WORD = _START + """
  $app.Visible = $false; $app.DisplayAlerts = 0; $app.AutomationSecurity = 3
  $o = $app.Options; $keep = @($o.UpdateLinksAtOpen, $o.UpdateLinksAtPrint, $o.UpdateFieldsAtPrint)
  $o.UpdateLinksAtOpen = $false; $o.UpdateLinksAtPrint = $false; $o.UpdateFieldsAtPrint = $false
  Say 'STAGE open'
  $doc = $app.Documents.Open($src, $false, $true, $false, $pw, $pw, $false, $pw, $pw)
  Say 'STAGE export'
  $doc.ExportAsFixedFormat($out, 17, $false, 0, 0, 1, 1, 0, $true, $true, 1, $true, $true, $false)
  Say 'DONE'
} catch { Fail $_.Exception }
finally {
  if ($app) {
    try { if ($doc) { $doc.Close([ref]0) } } catch {}
    try { $o.UpdateLinksAtOpen = $keep[0]; $o.UpdateLinksAtPrint = $keep[1]; $o.UpdateFieldsAtPrint = $keep[2] } catch {}
    if ($app.Documents.Count -eq 0) { $app.Quit([ref]0) } else { $app.Visible = $true; Say 'SHARED' }
  }
}
"""
# A sheet that is wider than the page would be cut into strips. It is made to fit, as long as it stays readable
# and nobody has set up the printing of the sheet.
_EXCEL = _START + """
  $app.Visible = $false; $app.DisplayAlerts = $false; $app.AutomationSecurity = 3; $app.EnableEvents = $false
  $none = [Type]::Missing
  Say 'STAGE open'
  $doc = $app.Workbooks.Open($src, 0, $true, $none, $pw, $pw, $true, $none, $none, $false, $false, $none, $false)
  Say 'STAGE export'
  $filled = $doc.Charts.Count
  foreach ($s in $doc.Worksheets) {
    if ($s.Visible -ne -1) { continue }
    try { $filled += $app.WorksheetFunction.CountA($s.UsedRange) + $s.Shapes.Count } catch { $filled++ }
    try {
      $p = $s.PageSetup
      if ($p.PrintArea -or $p.Zoom -ne 100) { continue }
      $long = 841.9; $short = 595.3
      if ($p.PaperSize -eq 1) { $long = 792; $short = 612 } elseif ($p.PaperSize -eq 8) { $long = 1190.6; $short = 841.9 }
      $sides = $p.LeftMargin + $p.RightMargin
      $wide = $s.UsedRange.Left + $s.UsedRange.Width
      $room = $short; if ($p.Orientation -eq 2) { $room = $long }
      if ($wide -le $room - $sides) { continue }
      if ($p.Orientation -ne 2 -and $wide -gt 1.2 * ($short - $sides)) { $room = $long }
      if (($room - $sides) / $wide -lt 0.4) { continue }
      if ($room -eq $long) { $p.Orientation = 2 }
      $p.Zoom = $false; $p.FitToPagesWide = 1; $p.FitToPagesTall = $false
    } catch {}
  }
  if ($filled -eq 0) { Say 'EMPTY' } else { $doc.ExportAsFixedFormat(0, $out, 0, $true, $false); Say 'DONE' }
} catch { Fail $_.Exception }
finally {
  if ($app) {
    try { if ($doc) { $doc.Close($false) } } catch {}
    if ($app.Workbooks.Count -eq 0) { $app.Quit() } else { $app.Visible = $true; $app.EnableEvents = $true; Say 'SHARED' }
  }
}
"""
_POWERPOINT = _START + """
  $keep = $app.AutomationSecurity; Say ('KEEP ' + [int]$keep); $app.AutomationSecurity = 3
  if ($before.Count) { Say 'SHARED' }
  Say 'STAGE open'
  $name = $src; if ($env:LEAFPEN_LOCKED) { $name = $src + '::' + $pw + '::' + $pw }
  $doc = $app.Presentations.Open($name, -1, 0, 0)
  Say 'STAGE export'
  if ($doc.Slides.Count -eq 0) { Say 'EMPTY' } else { $doc.SaveAs($out, 32); Say 'DONE' }
} catch { Fail $_.Exception }
finally {
  if ($app) {
    try { if ($doc) { $doc.Close() } } catch {}
    try { $app.AutomationSecurity = $keep } catch {}
    if (-not $before.Count) { if ($app.Presentations.Count -eq 0) { $app.Quit() } else { Say 'SHARED' } }
  }
}
"""
# After a stop, the user's own PowerPoint may still hold the private copy, without a window to close it.
_LET_GO = """
$app = [Runtime.InteropServices.Marshal]::GetActiveObject('PowerPoint.Application')
foreach ($p in @($app.Presentations)) { if ($p.FullName -like ($env:LEAFPEN_DIR + '*')) { $p.Saved = -1; $p.Close() } }
if ($env:LEAFPEN_KEEP) { $app.AutomationSecurity = [int]$env:LEAFPEN_KEEP }
"""
_SCRIPTS = {"word": _WORD, "excel": _EXCEL, "powerpoint": _POWERPOINT}
_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse">
<value>3</value></prop><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
</oor:items>"""


def kind_of(path: str) -> str | None:
    ext = os.path.splitext(path)[1].lower()
    return next((kind for kind, group in KINDS.items() if ext in group), None)


# ---- what is installed -----------------------------------------------------------------------------------------

def _has_office(kind: str) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, _PROGRAMS[kind][0] + r"\CLSID") as key:
                clsid = winreg.QueryValue(key, None)
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32", 0,
                                winreg.KEY_READ | view) as key:
                command = os.path.expandvars(winreg.QueryValue(key, None))
        except OSError:
            continue
        m = re.match(r'"([^"]+)"|(.+?\.exe)', command, re.I)
        if m and os.path.exists(m.group(1) or m.group(2)):
            return True
    return False


def _libreoffice() -> str | None:
    folders = []
    if sys.platform == "win32":
        import winreg

        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\LibreOffice\UNO\InstallPath", 0,
                                    winreg.KEY_READ | view) as key:
                    folders.append(winreg.QueryValue(key, None))
            except OSError:
                pass
        folders += [os.path.join(os.environ.get(name, ""), "LibreOffice", "program")
                    for name in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(name)]
    found = [os.path.join(f, "soffice.exe") for f in folders if f]
    return next((p for p in found if os.path.isfile(p)), None)


def converter(kind: str) -> str | None:
    """"office", "libreoffice" or None if this computer has no program for these files."""
    return "office" if _has_office(kind) else "libreoffice" if _libreoffice() else None


# ---- looking at the file first ---------------------------------------------------------------------------------

def _locked(data: bytes, ext: str) -> bool:
    """The file asks for a password before it opens. Office would show a dialog nobody can see."""
    if data.startswith(_COMPOUND):
        if any(name.encode("utf-16-le") in data for name in ("EncryptedPackage", "EncryptedSummary")):
            return True
        for at in range(512, len(data) - 32, 512):  # streams start at a sector
            if ext == ".doc" and data[at:at + 2] == b"\xec\xa5":
                return bool(struct.unpack_from("<H", data, at + 10)[0] & 0x0100)
            if ext == ".xls" and data[at:at + 2] == b"\x09\x08":
                pos = at
                for _ in range(20):
                    if pos + 4 > len(data):
                        break
                    record, length = struct.unpack_from("<HH", data, pos)
                    if record == 0x2F:
                        return True
                    pos += 4 + length
                return False
        return False
    if ext in (".odt", ".ods", ".odp"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return b"encryption-data" in z.read("META-INF/manifest.xml")
    return False


def check(data: bytes, ext: str) -> bool:
    """Whether the file has a password. Raises PdfError if it cannot be such a file at all."""
    broken = PdfError(tr("This file is damaged or is not a real Office document."))
    if data.startswith(_COMPOUND):
        if ext in (".odt", ".ods", ".odp", ".rtf"):
            raise broken
    elif ext in _ZIPPED:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                z.getinfo("META-INF/manifest.xml" if ext.startswith(".od") else "[Content_Types].xml")
        except (zipfile.BadZipFile, KeyError, OSError, ValueError) as e:
            raise broken from e
    elif ext == ".rtf" and not data.lstrip().startswith(b"{\\rt"):
        raise broken
    elif ext != ".rtf" and not data.lstrip()[:1] in (b"{", b"<", b"\x09"):  # .doc and .xls files are often RTF or HTML
        raise broken
    try:
        return _locked(data, ext)
    except (KeyError, zipfile.BadZipFile, OSError, RuntimeError, struct.error) as e:
        raise broken from e


# ---- running ---------------------------------------------------------------------------------------------------

def _powershell(script: str) -> list[str]:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    exe = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]


def _shows_window(pid: int) -> bool:
    """The user can see a window of this program, so something of theirs may be open in it."""
    found = []
    user32 = ctypes.windll.user32
    kind = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def look(window, _):
        owner = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(ctypes.c_void_p(window)):
            found.append(window)
        return not found

    user32.EnumWindows(kind(look), None)
    return bool(found)


def _end(pid: int, name: str) -> None:
    """End a program that was started here, unless the user has begun to use it."""
    if sys.platform == "win32" and not _shows_window(pid):
        subprocess.run(["taskkill", "/F", "/PID", str(pid), "/FI", f"IMAGENAME eq {name}.EXE"],
                       capture_output=True, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)


class OfficeRun:
    """One file on its way to PDF. Call `poll()` regularly until `finished`; then look at `data` and `error`."""

    def __init__(self, path: str, password: str | None = None):
        self.path = path
        self.finished = self.cancelled = False
        self.data: bytes | None = None  # the PDF
        self.error = ""
        self.needs_password = False  # `error` is about the password: ask for it and try again
        self._password = password
        self._kind = kind_of(path)
        self._folder = ""
        self._process: subprocess.Popen | None = None
        self._lines: list[str] = []
        self._pids: list[int] = []
        self._locked = self._shared = self._done = self._empty = False
        self._stage, self._detail = "", ""
        self._keep = ""  # macro setting of a PowerPoint that was already running
        self._deadline = 0.0
        self._cleaner: threading.Thread | None = None

    def start(self) -> None:
        """Raises PdfError if the file cannot be read or nothing on this computer can convert it."""
        try:
            self._start()
        except BaseException:
            self.finished = True
            self._clean()
            raise

    def _start(self) -> None:
        if self._kind is None:
            raise PdfError(tr("This is not a Word, Excel or PowerPoint file."))
        program = converter(self._kind)
        if program is None:
            raise PdfError(no_program_text())
        try:
            with open(self.path, "rb") as f:
                data = f.read()
        except OSError as e:
            raise PdfError(tr("Could not read the file: {error}", error=e.strerror or e)) from e
        ext = os.path.splitext(self.path)[1].lower()
        self._locked = check(data, ext)
        if self._locked and program == "libreoffice":
            raise PdfError(tr("This document is protected with a password. Only Microsoft Office can convert it; "
                              "or remove the password first."))
        if self._locked and not self._password:
            self.needs_password, self.finished = True, True
            self.error = tr("This document is protected with a password.")
            return
        # A copy: the original may be open, on a slow drive, or have a name Office stumbles over.
        try:
            self._folder = os.path.realpath(tempfile.mkdtemp(prefix="leafpen-office-"))
            source = os.path.join(self._folder, "document" + ext)
            with open(source, "wb") as f:
                f.write(data)
        except OSError as e:
            raise PdfError(tr("Could not write the result: {error}", error=e.strerror or e)) from e
        self._out = os.path.join(self._folder, "result.pdf")
        env = dict(os.environ)
        if program == "office":
            prog, exe = _PROGRAMS[self._kind]
            command = _powershell(_SCRIPTS[self._kind].replace("%(prog)s", prog).replace("%(exe)s", exe))
            # An unexpected question for a password fails with a wrong one instead of waiting unseen.
            env |= {"LEAFPEN_IN": source, "LEAFPEN_OUT": self._out, "LEAFPEN_PW": self._password or "leafpen",
                    "LEAFPEN_LOCKED": "1" if self._locked else ""}
        else:
            profile = pathlib.Path(self._folder, "profile")
            (profile / "user").mkdir(parents=True)
            (profile / "user" / "registrymodifications.xcu").write_text(_PROFILE, encoding="utf-8")
            command = [_libreoffice(), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore",
                       "--nodefault", "--nolockcheck", "--nologo", "--convert-to", "pdf", "--outdir", self._folder, source]
            self._out = os.path.join(self._folder, "document.pdf")
        self._run(command, env, program)

    def _run(self, command: list[str], env: dict[str, str], program: str) -> None:
        self._program = program
        try:
            self._process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW, cwd=self._folder)
        except OSError as e:
            raise PdfError(tr("The background process could not be started.")) from e
        self._deadline = time.monotonic() + TIMEOUT
        threading.Thread(target=self._listen, args=(self._process.stdout,), daemon=True).start()

    def _listen(self, stream) -> None:
        with stream:
            for line in stream:
                self._lines.append(line.decode("ascii", "ignore").strip())

    def _hear(self) -> None:
        while self._lines:
            word, _, rest = self._lines.pop(0).partition(" ")
            if word == "PID" and rest.isdigit():
                self._pids.append(int(rest))
            elif word == "KEEP":
                self._keep = rest
            elif word == "STAGE":
                self._stage = rest
            elif word == "SHARED":
                self._shared = True
            elif word == "EMPTY":
                self._empty = True
            elif word == "DONE":
                self._done = True
                self._deadline = min(self._deadline, time.monotonic() + 20)  # Office only has to close now
            elif word == "ERROR":
                try:
                    self._detail = " ".join(base64.b64decode(rest).decode("utf-8", "replace").split())[:300]
                except ValueError:
                    pass

    def poll(self) -> None:
        if self.finished:
            return
        ended = self._process.poll() is not None
        self._hear()
        if not ended and time.monotonic() < self._deadline:
            return
        if ended:
            time.sleep(0.05)  # its last lines
            self._hear()
            self._done = self._done or self._program == "libreoffice"
        if self._done:
            self._take_result()
        elif not ended:
            self.error = tr("The conversion took too long and was stopped. The document may be waiting for an answer: "
                            "open it in its own program once and try again.")
        else:
            self._explain()
        self._stop()

    def _take_result(self) -> None:
        try:
            with open(self._out, "rb") as f:
                self.data = f.read()
        except OSError:
            self.data = None
        if not self.data or not self.data.startswith(b"%PDF"):
            self.data = None
            self.error = tr("The document could not be converted. It may be damaged.")

    def _explain(self) -> None:
        if self._empty:
            self.error = tr("There is nothing to print in this document.")
        elif self._stage == "open" and self._locked:
            self.needs_password = True
            self.error = tr("The password is not correct.")
        elif self._stage == "open":
            self.error = tr("The document could not be opened. It may be damaged.")
        elif self._stage == "export":
            self.error = tr("The document could not be converted. It may be damaged.")
        else:
            self.error = tr("Microsoft Office could not be started.")
        if self._detail and not self.needs_password and not self._empty:
            self.error += "\n\n" + self._detail

    def cancel(self) -> None:
        if not self.finished:
            self.cancelled = True
            self._hear()
            self._stop()

    def _stop(self) -> None:
        self.finished = True
        self._cleaner = threading.Thread(target=self._clean)
        self._cleaner.start()

    def wait_clean(self, seconds: float = 30) -> None:
        """Until nothing of this conversion is left running."""
        if self._cleaner is not None:
            self._cleaner.join(seconds)

    def _clean(self) -> None:
        process = self._process
        stopped = process is not None and process.poll() is None
        if stopped and self._program == "office":
            for _ in range(150):  # Office is just starting: it must be known before it can be ended
                self._hear()
                if self._stage not in ("", "start") or process.poll() is not None:
                    break
                time.sleep(0.1)
        if stopped:
            if self._program == "libreoffice":  # it consists of two programs
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True,
                               stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
            else:
                process.kill()
            process.wait(10)
            self._hear()
        if process is not None and self._program == "office":
            if not self._shared:
                for pid in self._pids:
                    if not stopped:
                        time.sleep(1)  # Office takes a moment to leave by itself
                    _end(pid, _PROGRAMS[self._kind][1])
            elif self._kind == "powerpoint" and stopped:
                try:
                    subprocess.run(_powershell(_LET_GO), timeout=20, capture_output=True,
                                   env=os.environ | {"LEAFPEN_DIR": self._folder, "LEAFPEN_KEEP": self._keep},
                                   stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        for _ in range(50):
            if not self._folder or not os.path.exists(self._folder):
                break
            shutil.rmtree(self._folder, ignore_errors=True)
            time.sleep(0.1)


def no_program_text() -> str:
    return tr("To turn Word, Excel and PowerPoint files into PDF, Leafpen uses the Microsoft Office or LibreOffice on "
              "this computer, and neither was found. LibreOffice is free: libreoffice.org. Leafpen never uploads your "
              "documents to a website to convert them.")
