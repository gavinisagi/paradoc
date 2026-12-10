from pdftranslate.reference_marks import annotate_marks, reference_mismatch


def test_cross_page_and_extra_references():
    b = {"text":"See the result.● ●"}
    annotate_marks([b], {"●","●●"})
    assert not reference_mismatch(b, "见结果。●●")
    assert reference_mismatch(b, "见结果。")
    assert reference_mismatch(b, "见结果。●● 另外。●")


def test_glyph_guard_on_adjacent_lines():
    import pymupdf as fitz
    from pdftranslate.localizer import _exclude_preserved
    with fitz.open() as doc:
        page=doc.new_page()
        page.insert_text((40,60),"18",fontsize=15)
        page.insert_text((70,63),"Source",fontsize=11)
        page.insert_text((40,74),"continued",fontsize=11)
        blocks=page.get_text("dict")["blocks"]
        lines=[l for b in blocks for l in b["lines"]]
        glyph=fitz.Rect(lines[0]["bbox"]) + (-.15,-.15,.15,.15)
        for line in lines[1:]:
            for rect in _exclude_preserved(fitz.Rect(line["bbox"]),[glyph]):
                page.add_redact_annot(rect,fill=False)
        page.apply_redactions(images=0,graphics=0,text=0)
        assert page.get_text().strip()=="18"
