from pdftranslate.ocr_review import assess


def test_neighbor_confirmation_keeps_real_errors_visible():
    blocks = [{"marker": label, "lines": [{"bbox": {"x0": 20, "y0": y, "y1": y+10, "height": 10}}]}
              for label, y in zip(["a.", "b.", "c."], [20, 40, 60])]
    native = [(20, y, 150, y+10, label+" Text") for label, y in zip(["a.", "b.", "c."], [20, 40, 60])]
    optical = list(native)
    optical[1] = (20, 40, 150, 50, "9. Text")
    assert not assess(blocks, native, optical)["review"]
    assert assess(blocks, optical, optical)["review"]
    assert assess(blocks, native, optical[:1] + optical[2:])["review"]
