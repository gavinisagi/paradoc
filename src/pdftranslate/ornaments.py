"""Handle separately painted text ornaments without changing surrounding artwork."""

import html
import pymupdf as fitz


def underline_paths(scene):
    strokes = [
        d
        for d in scene.get("vector_drawings", [])
        if d["type"] == "s"
        and d["item_count"] == 1
        and d["bbox"]["height"] < 0.15
        and d["bbox"]["width"] > 2
    ]
    found = {}
    for block in scene["text_blocks"]:
        for line in block["lines"]:
            for span in line["spans"]:
                for stroke in strokes:
                    b, s = stroke["bbox"], span["bbox"]
                    if (
                        abs(b["x0"] - s["x0"]) <= 2
                        and abs(b["x1"] - s["x1"]) <= 3
                        and 0.1 <= b["y0"] - span["origin"][1] <= 0.24 * span["size"]
                    ):
                        found.setdefault(block["id"], []).append(
                            (stroke, span["text"].strip())
                        )
    return found


def retarget_underlines(page, scene, translations, paths):
    replacements = {}
    added = False
    for key, matches in paths.items():
        if key not in translations:
            continue
        block = next(b for b in scene["text_blocks"] if b["id"] == key)
        item = translations[key]
        full = "".join(block["text"].split()) == "".join(
            "".join(t.split()) for _, t in matches
        )
        # For partial runs a translator supplies <u> on the corresponding
        # phrase. Italic markup already carries the source emphasis as well.
        for rule, _ in matches:
            b = rule["bbox"]
            rect = fitz.Rect(b["x0"] - 1, b["y0"] - 1, b["x1"] + 1, b["y1"] + 1)
            page.add_redact_annot(rect, fill=False, cross_out=False)
            added = True
        if (
            full
            and item.get("translated_html")
            and "<u>" not in item["translated_html"]
        ):
            replacements[key] = dict(
                item, translated_html="<u>" + item["translated_html"] + "</u>"
            )
    if added:
        page.apply_redactions(
            images=0, graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED, text=1
        )
    return {**translations, **replacements}


def paint_outline_translations(page, scene, records, archive, insert, style):
    candidates = scene.get("outline_candidates", [])
    for record in records:
        i = record["candidate"]
        if not isinstance(i, int) or not 0 <= i < len(candidates):
            raise ValueError(f"Unknown outline candidate {i}")
        if (
            not record.get("source_text", "").strip()
            or not record.get("translation", "").strip()
        ):
            raise ValueError(
                "Confirm the source lettering and its translation before replacement"
            )
        b = candidates[i]
        rect = fitz.Rect(b["x0"], b["y0"], b["x1"], b["y1"])
        page.add_redact_annot(
            rect + (-0.5, -0.5, 0.5, 0.5), fill=False, cross_out=False
        )
        page.apply_redactions(
            images=0, graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED, text=1
        )
        insert(
            page,
            rect,
            html.escape(record["translation"]),
            "cover_title",
            archive,
            1,
            style(rect),
        )
