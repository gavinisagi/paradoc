from pdftranslate.agent import workflow
import pymupdf as fitz
import json


def test_repeated_folio_and_title_but_not_one_off_footer(tmp_path):
    source = tmp_path / "report.pdf"
    with fitz.open() as document:
        for i, label in enumerate(["Survey results", "Survey results", "Volume in litres"]):
            page = document.new_page()
            page.insert_text((40, 100), "A short observation.")
            page.insert_text((40, 815), str(i + 1))
            page.insert_text((220, 815), label)
        document.save(source)

    result = workflow(source, tmp_path / "task")
    with open(result["translations"], encoding="utf-8") as stream:
        pages = json.load(stream)["pages"]
    for number in ("1", "2"):
        assert any(block["role"] == "running_header" for block in pages[number].values())
    assert {block["role"] for block in pages["3"].values()} == {"body", "page_number"}
