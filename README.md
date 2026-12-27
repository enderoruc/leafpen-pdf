<div align="center">

# Leafpen PDF

**A free, offline PDF editor and signer for Windows.**
No accounts, no cloud, no watermarks. Your files never leave your computer.

![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D6)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB)

![Leafpen PDF](docs/screenshot.png)

</div>

## Features

- **Edit text**: change lines or whole paragraphs in place, or add new text. Per-word font, size, bold, italic and color; alignment and line spacing. Full Unicode support
- **Select and copy text**: drag over text, double-click a word, triple-click a line; copy, highlight or search it
- **Annotate**: highlight in any color, pen, rectangle, ellipse, line, arrow, sticky notes, stickers, stamps (save your own) and images, with a Select tool to move, resize and restyle them
- **Smart pen**: hold still at the end of a stroke and it turns into a clean line, arrow, rectangle or ellipse
- **Redact**: permanently remove text, images and drawings under marked areas or search matches
- **Organize pages**: rotate, delete, reorder, crop, insert pages from another PDF, extract pages
- **Page content**: watermarks, headers and footers with page numbers, bookmarks
- **Links**: follow page and web links (the full address is shown before your browser opens), and add, change or remove them
- **Forms**: fill in existing fields, or create text, checkbox, drop-down and list fields
- **Sign**: handwritten signatures (draw, type or scan) and PAdES digital signatures with a `.p12` / `.pfx` certificate, plus offline signature verification
- **PDF to Word**: a document you can really edit, with paragraphs, headings, lists, tables, pictures, links, columns,
  headers and footers. Ordinary letters, contracts, invoices and reports come out close to the original; pages with a
  complicated design are not reproduced exactly
- **PDF to Excel**: the tables of a PDF as sheets, with real numbers and dates (1.234,56 and 1,234.56). Phone numbers,
  IBANs and codes stay text, and nothing from a PDF ever becomes a formula
- **Word, Excel and PowerPoint to PDF**: with the Microsoft Office or LibreOffice on your computer. Nothing is uploaded
- **Export**: pages as PNG/JPEG, or a compressed copy of the PDF
- **Tools**: merge PDFs, split into separate PDFs (every page, every N pages or page ranges), create a PDF
  from images, protect with a password (AES-256) and permissions, remove a password, repair a damaged PDF.
  Drop several PDFs on the window to merge them, or images to make a PDF. iPhone photos (HEIC) work too
- **Compare two PDFs** side by side, with added, removed and changed text marked and an optional PDF report
- **Batch processing**: reduce, protect, watermark, export or convert (Word, Excel) many PDFs or whole folders at
  once, into a separate folder
- **Read and present**: night and sepia reading colors (on screen only, the file is not changed), and a full-screen
  presentation (F5) with a laser pointer
- **Gravity** (G): every letter on the page comes loose, falls and piles up; stir them, shake the window, and press G
  again to put them all back. The document is never changed
- **Invisible ink** (U): leave a message on the page that only shows up under Leafpen's UV torch, with a password if you
  like. Without a password it is hidden, not secret
- **Your handwriting** (W): write each letter once, and Leafpen writes any text the way you do, also into form fields.
  Your letters are stored only on your computer
- **Clips** (Ctrl+Shift+G): save the last seconds as a GIF to share, with the document's text blurred if you want
- **Themes**: Forest, Paper and Midnight, or the same as Windows (View › Theme)
- **Tabs**: several PDFs in one window; drag to reorder, middle-click or Ctrl+W to close, Ctrl+Tab to switch
- **Recovery**: unsaved work is backed up while you edit and offered again after a crash; your files change only when you save
- **Find and replace** (Ctrl+H): one match or all of them, across the document
- **Search** (Ctrl+F), **command palette** (Ctrl+K), undo/redo, recent files, and password-protected PDFs
- **English and Türkçe** interface, following your Windows language (Help › Language to change)
- **Windows integration** from the Help menu: show in "Open with" for PDF files, and shortcuts on the desktop
  and in the Start menu. They follow the folder if you move it; no administrator rights needed

## Install

Download `LeafpenPDF-v<version>-win64.zip` from the [Releases](https://github.com/enderoruc/leafpen-pdf/releases) page,
extract the whole folder and run `LeafpenPDF.exe`. It needs 64-bit Windows 10 or 11 and no installer or Python.

The executable is not code-signed, so Windows SmartScreen may warn you the first time.

## Run from source

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m leafpen [file.pdf]
```

To run the tests: `.venv\Scripts\python -m pip install pytest`, then `.venv\Scripts\python -m pytest`.

To build the executable and the release zip (its SHA-256 is printed):

```powershell
.venv\Scripts\python -m pip install pyinstaller
.\build.ps1
```

## Digital signatures

- Signing never modifies the original: the signed copy is saved as `*_signed.pdf`, and signatures already in the document stay valid.
- A self-signed identity created in the app proves a document has not changed since signing, but others will not see you as "verified" unless they trust your certificate. For legally recognized signatures, use a certificate from an authorized provider. Smart cards and USB tokens are not supported.
- Verification is offline and checks against the Windows root certificate store. Certificate revocation (CRL/OCSP) is not checked.

## Known limitations

- Edited text is rewritten in Arial, Times New Roman or Courier New, whichever is closest to the original font.
- Scanned (image-only) pages cannot be edited: there is no OCR. In a Word document they become pictures, and no
  tables can be read from them.
- Editing a digitally signed document invalidates its existing signatures. The app warns you before saving.
- Stamps are stored as images, so their text is not searchable.

## Contributing

Issues and pull requests are welcome. Please run the tests before opening a pull request.

All user-facing strings are written in English and wrapped in `tr("...")`. To add a language, copy
[`leafpen/lang/tr.py`](leafpen/lang/tr.py), translate the values and register the language in
[`leafpen/i18n.py`](leafpen/i18n.py).

## License

Leafpen PDF is licensed under the [GNU AGPL-3.0](LICENSE). This follows from PyMuPDF being AGPL-3.0:
if you distribute the application, including the compiled `.exe`, you must provide its source code under the same license.

Built with [PyMuPDF](https://github.com/pymupdf/PyMuPDF) (AGPL-3.0), [PySide6](https://www.qt.io/qt-for-python) (LGPL-3.0),
[pyHanko](https://github.com/MatthiasValvekens/pyHanko) (MIT), [cryptography](https://github.com/pyca/cryptography) (Apache-2.0 / BSD),
[Pillow](https://github.com/python-pillow/Pillow) (MIT-CMU) and [pillow-heif](https://github.com/bigcat88/pillow_heif)
(BSD-3-Clause; its binaries include libheif and libde265, LGPL-3.0, and x265, GPL-2.0).
Windows fonts (Arial, Times New Roman, Courier New) are not distributed; they are read from your system and embedded in the PDF you edit.
