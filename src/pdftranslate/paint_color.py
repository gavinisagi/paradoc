"""Recover solid text colors when a pattern paint has no RGB text-layer value."""
from collections import Counter

import pymupdf as fitz


def recover_pattern_text_colors(page, spans):
    # MuPDF reports RGB black for some glyphs painted through a pattern.
    # Conventional RGB/CMYK text needs no secondary render.
    if page.rotation or not spans or page.parent.xref_get_key(page.xref, "Resources/Pattern")[0] == "null":
        return
    scale = fitz.Matrix(2, 2)
    with fitz.open() as trial:
        trial.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
        target = trial[0]
        before = target.get_pixmap(matrix=scale, alpha=False, annots=False)
        target.add_redact_annot(target.rect, fill=False, cross_out=False)
        target.apply_redactions(images=0, graphics=0, text=0)
        after = target.get_pixmap(matrix=scale, alpha=False, annots=False)
        foreground, background = before.samples_mv, after.samples_mv
        for span in spans:
            if not span["text"].strip():
                continue
            b = span["bbox"]
            box=(fitz.Rect(b["x0"],b["y0"],b["x1"],b["y1"]) * scale).irect & before.irect
            if box.is_empty:
                continue
            colors = Counter()
            step=max(1,int((box.get_area()/6000)**.5))
            for y in range(box.y0,box.y1,step):
                for x in range(box.x0,box.x1,step):
                    off=(y-before.y)*before.stride+(x-before.x)*3
                    rgb=tuple(foreground[off:off+3])
                    bg=background[off:off+3]
                    if max(abs(rgb[c]-bg[c]) for c in range(3))>64:
                        colors[rgb]+=1
            if not colors:
                continue
            bins = Counter()
            for color,freq in colors.items():
                bins[tuple(v//32 for v in color)] += freq
            dominant,count=bins.most_common(1)[0]
            bucket = [(color,freq) for color,freq in colors.items()
                      if tuple(v//32 for v in color)==dominant]
            rgb=tuple(round(sum(c[j]*freq for c,freq in bucket)/count) for j in range(3))
            native=bytes.fromhex(span["color"].lstrip("#"))
            if count>=8 and count>=sum(colors.values())*.32 and max(abs(a-b) for a,b in zip(rgb,native))>=64:
                span["native_color"]=span["color"]
                span["color"]="#" + bytes(rgb).hex()
