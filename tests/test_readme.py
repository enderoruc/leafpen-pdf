"""The README files: download links of the current version, and links that lead somewhere."""
import re
from pathlib import Path

import pytest

from leafpen import APP_VERSION

ROOT = Path(__file__).resolve().parents[1]
READMES = ("README.md", "README.tr.md")


@pytest.mark.parametrize("name", READMES)
def test_download_links_are_for_this_version(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    links = re.findall(r"/releases/download/([^\s\"')]+)", text)
    assert links
    assert set(links) == {f"v{APP_VERSION}/LeafpenPDF-v{APP_VERSION}-win64.zip"}


@pytest.mark.parametrize("name", READMES)
def test_local_files_and_headings_exist(name):
    def anchors(file):
        heads = re.findall(r"^#+ (.+)$", (ROOT / file).read_text(encoding="utf-8"), re.M)
        return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}

    text = (ROOT / name).read_text(encoding="utf-8")
    for link in re.findall(r"\]\(([^)]+)\)|(?:href|src)=\"([^\"]+)\"", text):
        file, _, anchor = "".join(link).partition("#")
        if file.startswith("http"):
            continue
        assert (ROOT / (file or name)).is_file(), file
        assert not anchor or anchor in anchors(file or name), anchor
