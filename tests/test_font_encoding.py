import pymupdf as fitz
from pdftranslate.font_encoding import repair_extraction_fonts


def test_named_digit_overrides_bad_unicode_in_private_font_map():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((30, 60), "(", fontname="helv")
        font=page.get_fonts()[0][0]
        cmap=doc.get_new_xref()
        doc.update_object(cmap,"<<>>")
        doc.update_stream(cmap,b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
                          b"1 begincodespacerange <00> <ff> endcodespacerange\n"
                          b"1 beginbfchar <28><0028> endbfchar\n"
                          b"endcmap CMapName currentdict /CMap defineresource pop end end")
        doc.xref_set_key(font,"ToUnicode",f"{cmap} 0 R")
        doc.xref_set_key(font,"Encoding","<</Type/Encoding/BaseEncoding/WinAnsiEncoding/Differences[40/three.osf]>>")
        assert repair_extraction_fonts(doc)==[font]
        new_map=int(doc.xref_get_key(font,"ToUnicode")[1].split()[0])
        assert new_map!=cmap and b"<28><0033>" in doc.xref_stream(new_map)
        assert b"<28><0033>" not in doc.xref_stream(cmap)
