from unittest import TestCase

from pdftranslate.localizer import _aligned_number_rows


def column(x, labels):
    lines = []
    for i, label in enumerate(labels):
        y = 20 + i * 14
        lines.append({"text": label, "bbox": {"x0": x, "x1": x + 24, "y0": y, "y1": y + 12}})
    return {"id": "sample", "lines": lines, "bbox": {"x0": x, "x1": x + 24}}


def test_paired_rows_use_individual_anchors():
    labels = column(10, ["Opening", "Closing"])
    numbers = column(100, ["1", "8"])
    rows = _aligned_number_rows(labels, "开篇<br>结语", [numbers])
    assert [r["bbox"]["y0"] for r in rows] == [20, 34]
    with TestCase().assertRaisesRegex(ValueError, "2 translated rows"):
        _aligned_number_rows(labels, "开篇结语", [numbers])
    numbers["lines"][1]["bbox"]["y0"] += 5
    assert _aligned_number_rows(labels, "开篇结语", [numbers]) is None
