# Builds dist\LeafpenPDF\LeafpenPDF.exe (a self-contained folder; no Python needed on the target PC)
# and dist\LeafpenPDF-v<version>-win64.zip of that folder for distribution (its SHA-256 is printed).
# Exit codes are checked explicitly: PyInstaller logs to stderr, which PowerShell 5.1
# would otherwise treat as a terminating error.
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$assets = Join-Path $PSScriptRoot "leafpen\assets"

& $py -m pytest -q (Join-Path $PSScriptRoot "tests")
if ($LASTEXITCODE -ne 0) { throw "Tests failed; not building." }

# PyInstaller looks for missing DLLs in every PATH folder, so it would bundle copies from other programs
# (Java, Git...). Only Windows' own folders are searched, so the package does not depend on this PC.
$oldPath = $env:PATH
try {
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    & $py -m PyInstaller --noconfirm --clean --windowed --name LeafpenPDF `
        --icon (Join-Path $assets "icon.ico") --add-data "$assets;leafpen\assets" `
        --collect-submodules pyhanko --collect-submodules pyhanko_certvalidator `
        --exclude-module tkinter --exclude-module pytest `
        (Join-Path $PSScriptRoot "run.pyw")
} finally {
    $env:PATH = $oldPath
}
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

& $py (Join-Path $PSScriptRoot "tools\make_zip.py")
if ($LASTEXITCODE -ne 0) { throw "Zipping failed." }
Write-Host "Ready: dist\LeafpenPDF\LeafpenPDF.exe and the zip above"
