import json
from pathlib import Path
from xml.dom import minidom
from zipfile import ZipFile

import pytest

from pdftranslate.agent import workflow

SAMPLE = Path(__file__).resolve().parents[1] / "docs/examples/flatland/flatland-en.epub"


def test_epub_resume_and_preserve_links(tmp_path):
    root = tmp_path / "workspace"
    result = workflow(SAMPLE, root)
    assert result["status"] == "needs_translation"
    path = Path(result["translations"])
    data = json.loads(path.read_text())
    data["translation_status"] = "FROZEN"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Missing"):
        workflow(SAMPLE, root)
    for units in data["documents"].values():
        for unit in units.values():
            unit["zh"] = ["译文" for _ in unit["source"]]
    path.write_text(json.dumps(data))
    result = workflow(SAMPLE, root)
    assert result["status"] == "built"
    with ZipFile(SAMPLE) as source, ZipFile(result["files"]["parallel"]) as output:
        assert output.namelist()[0] == "mimetype"
        assert set(output.namelist()) == set(source.namelist())
        for name in output.namelist():
            if name.endswith((".jpg", ".css")):
                assert output.read(name) == source.read(name)
        chapter = minidom.parseString(output.read("OEBPS/s3.xhtml"))
        links = chapter.getElementsByTagName("a")
        assert sum(a.getAttribute("id") == "fr_1" for a in links) == 1
        assert sum(a.getAttribute("href") == "notes.xhtml#fn_1" for a in links) == 2
        assert "Our Women are Straight Lines." in chapter.toxml()
        assert "译文" in chapter.toxml()
    with ZipFile(result["files"]["chinese"]) as book:
        chapter = book.read("OEBPS/s3.xhtml").decode()
        assert "Our Women are Straight Lines." not in chapter
        assert "译文" in chapter
