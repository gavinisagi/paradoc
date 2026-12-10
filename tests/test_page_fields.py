from pdftranslate.page_units import separate_columns


def line(text, x, y, w):
    return {
        "text": text,
        "bbox": {"x0": x, "y0": y, "x1": x + w, "y1": y + 10, "width": w, "height": 10},
    }


def test_parallel_fields_and_wrapped_title():
    block = {
        "id": "a",
        "lines": [
            line("A long", 100, 20, 45),
            line("subtitle", 100, 31, 40),
            line("Title", 20, 20, 25),
        ],
    }
    parts = separate_columns(block)
    assert [b["text"] for b in parts] == ["A long\nsubtitle", "Title"]


def test_wrapped_body_and_hanging_numbers_are_not_columns():
    block = {
        "id": "p",
        "lines": [
            line("1", 20, 20, 4),
            line("Text", 35, 20, 140),
            line("continues here.", 35, 31, 90),
        ],
    }
    assert separate_columns(block) == [block]
