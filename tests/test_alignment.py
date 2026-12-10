import pymupdf as fitz

from pdftranslate.localizer import _source_alignment


def block(rows):
    lines = []
    for i, (left, right) in enumerate(rows):
        lines.append({"text": "line", "bbox": {"x0": left, "x1": right, "y0": i * 12, "y1": i * 12 + 10}})
    return {"lines": lines, "bbox": {"x0": min(x for x, _ in rows), "x1": max(x for _, x in rows),
                                     "y0": 0, "y1": lines[-1]["bbox"]["y1"]}}


def test_column_evidence():
    column = block([(40, 300), (40, 300), (40, 180)])
    for rows, expected in [
        ([(40, 300), (40, 299), (40, 200)], "left"),
        ([(50, 300), (40, 300), (40, 299)], "left"),
        ([(40, 300), (60, 280), (90, 250)], "center"),
        ([(230, 300), (190, 300)], "right"),
    ]:
        assert _source_alignment(block(rows), [column], []) == expected


def test_single_label_needs_local_anchor():
    label = block([(80, 120)])
    assert _source_alignment(label, [], []) == "left"
    assert _source_alignment(label, [], [fitz.Rect(50, -5, 150, 15)]) == "center"


def test_display_heading_inset_within_prose_column():
    column = block([(40, 300), (40, 300), (40, 180)])
    title = block([(100, 240)])
    title["bbox"]["y1"] = title["lines"][0]["bbox"]["y1"] = 16
    assert _source_alignment(title, [column], []) == "center"
    assert _source_alignment(block([(100, 240)]), [column], []) == "left"
