"""Optional, read-only OCR audit of a source PDF and its page-aligned translation."""
import argparse
import json
import re
import time
import unicodedata
from pathlib import Path

import pymupdf as fitz

from .inspector import inspect_page
from .page_units import page_units
from .font_encoding import repair_extraction_fonts
from .localizer import _source_alignment


def load_engine(model_dir):
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

    params = {"Global.use_cls": False, "EngineConfig.onnxruntime.intra_op_num_threads": 4,
              "EngineConfig.onnxruntime.inter_op_num_threads": 1, "Rec.lang_type": LangRec.CH}
    for stage in ("Det", "Rec"):
        params[stage + ".ocr_version"] = OCRVersion.PPOCRV5
        params[stage + ".model_type"] = ModelType.MOBILE
        if model_dir:
            path = model_dir / (stage.lower() + ".onnx")
            if not path.is_file():
                raise ValueError(f"Missing local model: {path}")
            params[stage + ".model_path"] = str(path)
    return RapidOCR(params=params)


def native_lines(page):
    return [(*line["bbox"], "".join(s["text"] for s in line["spans"]).strip())
            for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])]


def anchored(lines, box):
    x, y = box["x0"], (box["y0"] + box["y1"]) / 2
    matches = [line for line in lines if abs(line[0] - x) < 10
               and abs((line[1] + line[3]) / 2 - y) < box["height"] * 0.85]
    return min(matches, key=lambda a: abs((a[1] + a[3]) / 2 - y) + abs(a[0] - x),
               default=(0, 0, 0, 0, ""))[4]


def starts_with(text, marker):
    text = unicodedata.normalize("NFKC", text).lstrip()
    marker = unicodedata.normalize("NFKC", marker)
    return bool(re.match(re.escape(marker.rstrip(".)") or marker) + r"(?![A-Za-z0-9])", text))


def assess(blocks, native, optical):
    checks = []
    for block in blocks:
        if label := block.get("marker"):
            box = block["lines"][0]["bbox"]
            seen, stored = anchored(optical, box), anchored(native, box)
            checks.append({"expected": label, "ocr": seen[:12], "pdf": stored[:12],
                           "ocr_match": starts_with(seen, label), "pdf_match": starts_with(stored, label)})
    issues, hints = [], []
    for i, c in enumerate(checks):
        if c["ocr_match"] and c["pdf_match"]:
            continue
        neighbors = checks[max(0, i-1):i] + checks[i+1:i+2]
        supported = neighbors and all(n["ocr_match"] and n["pdf_match"] for n in neighbors)
        if c["pdf_match"] and c["ocr"] and supported:
            hints.append(c)
        else:
            issues.append(c)
    run = longest = 0
    for x, y, right, bottom, text in native:
        if len(text) < 6:
            continue
        hit = any(abs((a[1]+a[3]-y-bottom)/2) < (bottom-y)*0.8
                  and min(a[2], right)-max(a[0], x) > (right-x)*0.45 for a in optical)
        run = 0 if hit else run + 1
        longest = max(longest, run)
    return {"review": bool(issues or longest >= 2), "marker_issues": issues,
            "ocr_disagreements": hints, "consecutive_uncovered_lines": longest,
            "expected_markers": len(checks)}


def layout_offsets(scene, native, optical):
    """Check comparable anchors only when the translated glyphs are visible."""
    blocks = scene["text_blocks"]
    indents = {}
    issues = []
    for block in blocks:
        lines = [line for line in block["lines"] if line["text"].strip()]
        if not lines:
            continue
        box = lines[0]["bbox"]
        height = box["height"]
        if len(lines) >= 3:
            body_edge = lines[1]["bbox"]["x0"]
            if (0.6 * height < box["x0"] - body_edge < 3 * height
                    and all(abs(line["bbox"]["x0"] - body_edge) <= 2 for line in lines[1:])):
                indents.setdefault(round(box["x0"]/2), []).append(box)
        elif len(lines) == 1 and _source_alignment(block, blocks, []) == "center":
            mid = (box["y0"] + box["y1"]) / 2
            near = [a for a in native if abs((a[1]+a[3])/2-mid) < height*0.6
                    and a[0] < box["x1"] and a[2] > box["x0"]]
            if len(near) == 1:
                a = near[0]
                offset = (a[0]+a[2]-box["x0"]-box["x1"])/2
                if abs(offset) > height and any(abs(b[0]-a[0]) < height and
                        abs((b[1]+b[3])/2-mid) < height for b in optical):
                    issues.append({"kind": "heading_center", "source": block["id"], "dx_pt": round(offset, 1)})
    for column, boxes in indents.items():
        starts = sorted((a for a in native if abs(a[0]-column*2) <= 2 and len(a[4]) >= 5),
                        key=lambda a: a[1])
        if len(starts) != len(boxes) or len(boxes) < 3:
            continue
        offsets = [round(a[1]-b["y0"], 1) for a,b in zip(starts, sorted(boxes,key=lambda b:b["y0"]))
                   if abs(a[1]-b["y0"]) > 2*b["height"] and any(abs(o[0]-a[0]) <= 6 and
                   abs((o[1]+o[3]-a[1]-a[3])/2) < b["height"] for o in optical)]
        if len(offsets) >= 2:
            issues.append({"kind": "paragraph_starts", "dy_pt": offsets})
    return issues


def missing_preserved(blocks, native):
    """Match preserved glyphs at their original coordinates, including tiny folios."""
    missing = []
    for block in blocks:
        if not block.get("preserve_glyphs"):
            continue
        for line in block["lines"]:
            text = "".join(line["text"].split())
            if not text:
                continue
            box = line["bbox"]
            # The render engine may combine adjacent runs into one output line.
            if not any(abs(x-box["x0"])<2 and abs(y-box["y0"])<2
                       and "".join(value.split()).startswith(text)
                       for x,y,_,_,value in native):
                missing.append({"id":block["id"], "expected":text,
                                "x":round(box["x0"],1),"y":round(box["y0"],1)})
    return missing


def audit(source, target, pages, engine):
    import numpy as np

    if len(source) != len(target):
        raise ValueError("Provide source and translated PDFs with corresponding pages and equal page counts")
    repair_extraction_fonts(source)
    results = []
    for n in pages:
        if not 1 <= n <= len(source):
            raise ValueError(f"Invalid source page {n}")
        start = time.perf_counter()
        page = target[n-1]
        if source[n-1].rect != page.rect:
            raise ValueError(f"Source and translation page sizes differ on page {n}")
        scene, _ = inspect_page(source[n-1])
        pix = page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5), colorspace=fitz.csRGB, alpha=False)
        image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        res = engine(image[:, :, ::-1].copy())
        optical = []
        if res.boxes is not None:
            for box, text in zip(res.boxes, res.txts):
                x, y = (box / 2.5).T
                optical.append((min(x), min(y), max(x), max(y), text))
        native = native_lines(page)
        blocks = page_units(scene)["text_blocks"]
        result = assess(blocks, native, optical)
        result["preserved_glyphs_missing"] = missing_preserved(blocks,native)
        result["review"] |= bool(result["preserved_glyphs_missing"])
        result["layout_issues"] = layout_offsets(scene, native, optical)
        result["review"] |= bool(result["layout_issues"])
        if not optical and not native:
            result.update(review=True, no_text_evidence=True)
        results.append(dict(page=n, seconds=round(time.perf_counter()-start, 3), **result))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("translated", type=Path)
    parser.add_argument("--pages", nargs="+", type=int)
    parser.add_argument("--model-dir", type=Path, help="Local det.onnx and rec.onnx")
    args = parser.parse_args()
    try:
        engine = load_engine(args.model_dir)
        with fitz.open(args.source) as source, fitz.open(args.translated) as target:
            rows = audit(source, target, args.pages or range(1, len(source)+1), engine)
    except ImportError as exc:
        parser.exit(1, f"Install the ocr optional dependencies: {exc}\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"ParaDoc: {exc}\n")
    print(json.dumps({"pages": rows, "review_pages": [r["page"] for r in rows if r["review"]]},
                     ensure_ascii=False, indent=2))
