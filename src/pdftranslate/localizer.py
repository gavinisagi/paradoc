from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import math
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pymupdf as fitz

from pdftranslate.ornaments import retarget_underlines, paint_outline_translations, underline_paths
from pdftranslate.cross_page import validate_cross_page_flows


FONT_DIR = Path(os.environ.get("PARADOC_FONT_DIR", r"C:\Windows\Fonts"))
SERIF_FONT = FONT_DIR / "NotoSerifSC-VF.ttf"
SANS_FONT = FONT_DIR / "NotoSansSC-VF.ttf"


@dataclass(frozen=True)
class TextStyle:
    family: str
    size: float
    line_height: float
    color: str
    align: str = "left"
    min_scale: float = 0.86
    weight: int = 400


ROLE_STYLES = {
    "cover_title": TextStyle("NotoSansSC", 13.2, 1.22, "#231f20"),
    "chapter_title": TextStyle("NotoSansSC", 13.2, 1.18, "#231f20"),
    "section_title": TextStyle("NotoSansSC", 13.2, 1.0, "#231f20"),
    "section_label": TextStyle("NotoSansSC", 9.0, 1.0, "#231f20", "left", 0.82, 600),
    "body": TextStyle("NotoSerifSC", 9.35, 1.34, "#231f20", "left", 0.68),
    "interview": TextStyle("NotoSerifSC", 9.35, 1.34, "#231f20", "left", 0.68),
    "caption": TextStyle("NotoSansSC", 7.1, 1.28, "#999a9c", "left"),
    "caption_dark": TextStyle("NotoSansSC", 7.1, 1.28, "#231f20", "left"),
    "footnote": TextStyle("NotoSerifSC", 6.75, 1.28, "#231f20", "left", 0.88),
    "sidebar": TextStyle("NotoSansSC", 6.95, 1.24, "#999a9c", "left", 0.88),
    "chart_axis_vertical": TextStyle("NotoSansSC", 6.5, 1.0, "#999a9c", "center", 0.9),
    "chart_label": TextStyle("NotoSansSC", 6.5, 1.0, "#999a9c", "center", 0.9),
    "diagram_label": TextStyle("NotoSansSC", 7.0, 1.0, "#231f20", "center", 0.82, 500),
    "diagram_intro": TextStyle("NotoSansSC", 9.4, 1.18, "#231f20", "left", 0.88, 500),
    "diagram_caption": TextStyle("NotoSansSC", 7.8, 1.0, "#231f20", "left", 0.88, 600),
    "glossary": TextStyle("NotoSansSC", 8.7, 1.22, "#231f20", "left", 0.82, 500),
    "colophon": TextStyle("NotoSansSC", 7.1, 1.12, "#231f20", "left", 0.82, 400),
    "running_header": TextStyle("NotoSansSC", 7.2, 1.0, "#231f20", "left", 0.92),
    "page_number": TextStyle("NotoSansSC", 7.2, 1.0, "#231f20", "left", 0.92),
    # Front-matter roles extracted from the retail edition. They share the
    # established book typography rather than falling back to a generic style.
    "heading": TextStyle("NotoSansSC", 13.2, 1.18, "#231f20"),
    "epigraph": TextStyle("NotoSerifSC", 9.35, 1.34, "#231f20"),
    "byline": TextStyle("NotoSansSC", 8.7, 1.22, "#231f20"),
    "reference": TextStyle("NotoSerifSC", 6.75, 1.28, "#231f20", "left", 0.88),
}


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _rect(block: dict[str, Any]) -> fitz.Rect:
    box = block["bbox"]
    return fitz.Rect(box["x0"], box["y0"], box["x1"], box["y1"])


def _css(style: TextStyle, style_scale: float = 1.0) -> str:
    bold_faces = ""
    if os.environ.get("PARADOC_BOLD_FONT"):
        bold_faces = "\n".join(
            f"@font-face {{ font-family: {family}; font-weight: bold; src: url(ParaDocBold.otf); }}"
            for family in ("NotoSerifSC", "NotoSansSC")
        )
    return f"""
    @font-face {{ font-family: NotoSerifSC; src: url(NotoSerifSC-VF.ttf); }}
    @font-face {{ font-family: NotoSansSC; src: url(NotoSansSC-VF.ttf); }}
    {bold_faces}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 0;
      font-family: {style.family};
      font-size: {style.size * style_scale}pt;
      line-height: {style.line_height};
      color: {style.color};
      text-align: {style.align};
      font-weight: {style.weight};
    }}
    p, div {{ margin: 0; padding: 0; }}
    .speaker {{
      display: block;
      width: 100%;
      clear: both;
      font-family: NotoSerifSC;
      font-weight: 700;
      text-align: center;
      letter-spacing: 0.04em;
      margin-bottom: 1.5pt;
    }}
    .first-line-indent {{ text-indent: 2em; }}
    .ordinal {{ color: #999a9c; float: left; }}
    .fnmark {{
      font-family: NotoSansSC;
      font-size: 0.48em;
      font-weight: 400;
      color: #8f9092;
      vertical-align: 0.18em;
      letter-spacing: 0.08em;
    }}
    sup {{ font-size: 0.68em; vertical-align: super; }}
    """


def _regular_archive() -> tuple[fitz.Archive, dict[str, str]]:
    if not os.environ.get("PARADOC_FONT_DIR") and not (SERIF_FONT.exists() and SANS_FONT.exists()):
        archive = fitz.Archive()
        font = fitz.Font("cjk").buffer
        for filename in (SERIF_FONT.name, SANS_FONT.name):
            archive.add(font, filename)
        return archive, {"serif": "MuPDF built-in CJK", "sans": "MuPDF built-in CJK"}
    if not SERIF_FONT.exists() or not SANS_FONT.exists():
        raise FileNotFoundError(
            f"Expected {SERIF_FONT} and {SANS_FONT}. Set PARADOC_FONT_DIR to their directory."
        )
    return fitz.Archive(str(SERIF_FONT.parent)), {"serif": str(SERIF_FONT), "sans": str(SANS_FONT)}


def _make_archive() -> tuple[fitz.Archive, dict[str, str]]:
    archive, fonts = _regular_archive()
    bold = os.environ.get("PARADOC_BOLD_FONT")
    if bold:
        archive.add(Path(bold).read_bytes(), "ParaDocBold.otf")
        fonts["bold"] = bold
    return archive, fonts


def _source_alignment(block, text_blocks, frames):
    box = _rect(block)
    rows = [_rect(line) for line in block["lines"] if line["text"].strip()]
    if not rows or box.width <= 0:
        return "left"
    containers = [frame for frame in frames if frame.contains(box)]
    frame = min(containers, key=lambda rect: rect.get_area()) if containers else None
    if frame is None:
        # Prefer a nearby paragraph in this column with recurrent full-width
        # lines. A title spanning columns cannot serve as a column reference.
        neighbors = []
        for other in text_blocks:
            if other is block or len(other["lines"]) < 3:
                continue
            bounds = _rect(other)
            if bounds.x0 - 3 > box.x0 or bounds.x1 + 3 < box.x1:
                continue
            full = sum(abs(line["bbox"]["x0"] - bounds.x0) < 3 and
                       abs(line["bbox"]["x1"] - bounds.x1) < 3 for line in other["lines"])
            distance = max(0, bounds.y0 - box.y1, box.y0 - bounds.y1)
            if full >= 2 and distance < 2 * bounds.width:
                neighbors.append((distance, bounds, other))
        if neighbors:
            _, frame, paragraph = min(neighbors, key=lambda pair: pair[0])
            # A single display heading can be centered within a prose column.
            # Require type hierarchy and clear inset on both sides.
            heights = sorted(_rect(line).height for line in paragraph["lines"] if line["text"].strip())
            if (len(rows) == 1 and heights and box.height >= 1.2 * heights[len(heights)//2]
                    and min(box.x0-frame.x0, frame.x1-box.x1) > frame.width * 0.06
                    and abs(box.x0 + box.x1 - frame.x0 - frame.x1) <= 6):
                return "center"
    tol = min(3, max(1, (frame or box).width * 0.012))
    informative = [r for r in rows if frame is None or
                   max(abs(r.x0 - frame.x0), abs(r.x1 - frame.x1)) > 2 * tol]
    if not informative:
        return "left"
    left = [r.x0 for r in informative]
    right = [r.x1 for r in informative]
    centers = [(r.x0 + r.x1) / 2 for r in informative]
    if frame is not None and all(abs(x - frame.x0) <= tol for x in left):
        return "left"
    if len(rows) == 1 and containers:
        if abs(centers[0] - (frame.x0 + frame.x1) / 2) <= tol:
            return "center"
    # Distinct short lines of different lengths sharing an axis are
    # positive evidence even when the PDF producer split a masthead into blocks.
    if frame is not None and box.width < .76*frame.width:
        axis = (frame.x0+frame.x1)/2
        if all(abs(c-axis) <= tol for c in centers):
            for other in text_blocks:
                if other is block:
                    continue
                bounds = _rect(other)
                distance = max(0, bounds.y0-box.y1, box.y0-bounds.y1)
                if (distance <= max(box.height, bounds.height)*1.5
                        and abs(bounds.width-box.width) > tol*2
                        and abs((bounds.x0+bounds.x1)/2-axis)<=tol
                        and bounds.width < frame.width*.76):
                    return "center"
    if max(left) - min(left) > 2 * tol:
        if max(centers) - min(centers) <= tol:
            return "center"
        if max(right) - min(right) <= tol:
            return "right"
    return "left"


def _source_style(block, role, item, page_width):
    lines = block.get("lines", [])
    spans = [s for line in lines for s in line["spans"] if s["text"].strip()]
    base = ROLE_STYLES[role]
    if not spans:
        return base
    dominant = max(spans, key=lambda span: len(span["text"].strip()))
    size = dominant["size"]
    leading = base.line_height
    bold = all((span["flags"] & 16) or "bold" in span["font"].lower()
               for span in spans)
    return replace(base, size=item.get("font_size", size), color=dominant["color"],
                   line_height=leading, align=item.get("align", base.align),
                   weight=700 if bold else base.weight)


def _insert_translation(
    page: fitz.Page,
    rect: fitz.Rect,
    html: str,
    role: str,
    archive: fitz.Archive,
    style_scale: float = 1.0,
    style: TextStyle | None = None,
) -> dict[str, Any]:
    style = style or ROLE_STYLES[role]
    rotate = 90 if role == "chart_axis_vertical" else 0
    # Keep a reference attached to its preceding text even at a CJK line break.
    html = re.sub(r"([^<>\s]{1,2})(<sup>[^<>]+</sup>)",
                  r'<span style="white-space:nowrap">\1\2</span>', html)
    rendered_html = html.replace("●", "<span class='fnmark'>●</span>")
    # The legacy fixed-box renderer must never make Chinese unreadable merely
    # to preserve an English extraction rectangle.  Pages that cannot fit at
    # the documented minimum belong to the semantic reflow pipeline instead.
    scale_low = style.min_scale
    spare_height, scale = page.insert_htmlbox(
        rect,
        rendered_html,
        css=_css(style, style_scale),
        archive=archive,
        rotate=rotate,
        scale_low=scale_low,
        overlay=True,
    )
    if spare_height < 0:
        raise RuntimeError(f"Translation does not fit role={role} rect={list(rect)}")
    if scale + 1e-6 < scale_low:
        raise RuntimeError(f"Translation scale {scale:.3f} is below minimum {scale_low:.3f}")
    if scale >= 0.995:
        status = "FIT_OK"
    else:
        status = "FONT_SIZE_ADJUSTED"
    return {
        "status": status,
        "scale": round(scale, 4),
        "spare_height": round(spare_height, 3),
        "effective_font_size": round(style.size * style_scale * scale, 3),
        "preferred_font_size": round(style.size * style_scale, 3),
        "minimum_scale": style.min_scale,
    }


def _ruled_rows(block, html, drawings):
    """Split only when full-width internal rules correspond to translated rows."""
    box = _rect(block)
    midlines = [(l["bbox"]["y0"]+l["bbox"]["y1"])/2 for l in block["lines"] if l["text"].strip()]
    if len(midlines) < 2:
        return None
    cuts = sorted({round(rule["bbox"]["y0"], 2) for rule in drawings
                   if rule["type"] == "s" and rule["bbox"]["height"] < 0.6
                   and rule["bbox"]["x0"] <= box.x0 + 2
                   and rule["bbox"]["x1"] >= box.x1 - 4
                   and min(midlines) < rule["bbox"]["y0"] < max(midlines)})
    if not cuts:
        return None
    parts = re.split(r"<br\s*/?>", html, flags=re.I)
    if len(parts) != len(cuts) + 1:
        raise ValueError(f"{block['id']}: horizontal rules divide the source into "
                         f"{len(cuts) + 1} rows; supply matching translated rows or explicit fragments")
    fragments = []
    for top, bottom, part in zip([box.y0, *cuts], [*cuts, box.y1], parts):
        fragments.append({"translated_html": part, "align": "left",
                          "bbox": {"x0": box.x0, "x1": box.x1,
                                   "y0": top + 0.7, "y1": bottom - 0.7}})
    return fragments


def _aligned_number_rows(block, html, number_columns):
    """Lock a label to its source row when a separate numeric column corroborates it."""
    lines = [line for line in block["lines"] if line["text"].strip()]
    if len(lines) < 2:
        return None
    for column in number_columns:
        numbers = [line for line in column["lines"] if line["text"].strip()]
        if len(lines) != len(numbers) or block["bbox"]["x1"] >= column["bbox"]["x0"]:
            continue
        if not all(abs(a["bbox"]["y0"] - b["bbox"]["y0"]) < 2 for a, b in zip(lines, numbers)):
            continue
        rows = re.split(r"<br\s*/?>", html, flags=re.I)
        if len(rows) != len(lines):
            raise ValueError(f"{block['id']}: preserve the {len(lines)} translated rows paired with numbers using <br>")
        return [dict(translated_html=text, bbox=line["bbox"], align="left")
                for text, line in zip(rows, lines)]
    return None


def _exclude_preserved(band, protected):
    """Remove glyphs only where the editing band misses protected text."""
    pieces = [band]
    for keep in protected:
        remaining = []
        for rect in pieces:
            cut = rect & keep
            if cut.is_empty:
                remaining.append(rect)
                continue
            candidates = [fitz.Rect(rect.x0, rect.y0, rect.x1, cut.y0),
                          fitz.Rect(rect.x0, cut.y1, rect.x1, rect.y1),
                          fitz.Rect(rect.x0, cut.y0, cut.x0, cut.y1),
                          fitz.Rect(cut.x1, cut.y0, rect.x1, cut.y1)]
            remaining.extend(r for r in candidates if r.height>.1 and r.width>.1)
        pieces = remaining
    return pieces


def localize_page(
    page: fitz.Page,
    source_page: fitz.Page,
    page_scene: dict[str, Any],
    translations: dict[str, Any],
    archive: fitz.Archive,
    style_scale: float = 1.0,
    auto_flow_max_gap: float | None = None,
    body_sizes: dict[float, float] | None = None,
) -> list[dict[str, Any]]:
    underlines = underline_paths(page_scene)
    translations = retarget_underlines(page, page_scene, translations, underlines)
    ornaments = {id(rule) for matches in underlines.values() for rule, _ in matches}
    dividers = [rule for rule in page_scene.get("vector_drawings", []) if id(rule) not in ornaments]
    blocks = {block["id"]: block for block in page_scene["text_blocks"]}
    source_sizes = sorted({_source_style(blocks[key], item["role"], {}, page.rect.width).size
                           for key, item in translations.items()
                           if key in blocks and item["role"] in {"body", "interview"}})
    nominal_sizes = {}
    for value in source_sizes:
        if not nominal_sizes or value - nominal > 0.2:
            nominal = value
        nominal_sizes[value] = nominal

    frames = [fitz.Rect(path["items"][0][1]) for path in source_page.get_drawings()
              if path["type"] in {"s", "fs"} and len(path["items"]) == 1
              and path["items"][0][0] == "re"]
    vertical_axes = []
    for path in source_page.get_drawings():
        for item in path["items"]:
            if item[0]=="l" and abs(item[1].x-item[2].x)<.5 and abs(item[1].y-item[2].y)>6:
                vertical_axes.append((item[1].x,min(item[1].y,item[2].y),max(item[1].y,item[2].y)))
    # On a display page, several independent, differently sized labels can
    # establish an axis even when there is no body paragraph for reference.
    display_boxes = [_rect(b) for b in blocks.values() if len(b["lines"]) <= 2
                     and not b.get("marker") and not b.get("list_item")]
    display_only = all(len(b["lines"]) <= 2 for b in blocks.values())
    table_columns = any(b.get("preserve_glyphs") and len(b["lines"]) >= 3
                        for b in blocks.values())
    alignments = {}

    def page_style(block, role, item):
        style = _source_style(block, role, item, page.rect.width)
        if block.get("list_item") or block.get("marker") or block.get("note_label"):
            style = replace(style, align="left")
        elif "align" not in item and style.align == "left":
            key = block["id"]
            if key not in alignments:
                alignments[key] = _source_alignment(block, blocks.values(), frames)
            style = replace(style, align=alignments[key])
        if "align" not in item and not (block.get("list_item") or block.get("note_label")):
            rect = _rect(block)
            axis = (rect.x0+rect.x1)/2
            # A label next to a vertical arrow shares its centerline.
            if len(block["lines"]) <= 2 and any(abs(x-axis)<=3 and
                    0 <= max(y0-rect.y1,rect.y0-y1) <= max(12, rect.height*1.6)
                    for x,y0,y1 in vertical_axes):
                style = replace(style, align="center")
            page_axis = page.rect.width / 2
            if len(block["lines"]) <= 2 and abs(axis-page_axis) <= 2 and rect.width < .8*page.rect.width:
                peers = [r for r in display_boxes if abs((r.x0+r.x1)/2-axis)<=2
                         and abs(r.width-rect.width)>5]
                if (display_only and len(peers)>=2) or (table_columns and rect.y1 < page.rect.height*.22):
                    style = replace(style, align="center")
            if block.get("paired_field") and abs(axis-page.rect.width/2)<=page.rect.width*.06:
                style = replace(style, align="center")
        if role in {"body", "interview"}:
            source = _source_style(block, role, {}, page.rect.width)
            # PDF producers introduce small numeric jitter within a nominal size.
            nominal = nominal_sizes[source.size]
            size = nominal if body_sizes is None else body_sizes[round(nominal * style_scale, 3)]
            style = replace(style, size=size, min_scale=style.min_scale if body_sizes is None else 1)
        return style

    unknown = set(translations) - set(blocks)
    if unknown:
        raise KeyError(f"Unknown block IDs on page {page.number + 1}: {sorted(unknown)}")

    editable = {
        block_id: item
        for block_id, item in translations.items()
        if item["role"] != "page_number"
        and (not item["role"].startswith("chart_") or item.get("fragments"))
    }
    # A running title and a folio are often extracted as one block even
    # though they occupy independent positions on the same baseline.
    for key, item in list(editable.items()):
        lines = blocks[key].get("lines", [])
        if item["role"] != "running_header" or len(lines) != 2 or item.get("fragments"):
            continue
        folios = [line for line in lines if line["text"].strip().isdigit()]
        if len(folios) != 1:
            continue
        folio = folios[0]
        title = next(line for line in lines if line is not folio)
        if abs(title["bbox"]["y0"] - folio["bbox"]["y0"]) > 3:
            continue
        number = folio["text"].strip()
        html = item["translated_html"].strip()
        if html.startswith(number) and html[len(number):len(number)+1].isspace():
            html = html[len(number):].strip()
        center = (title["bbox"]["x0"] + title["bbox"]["x1"]) / 2
        align = "center" if abs(center - page.rect.width / 2) < 3 else "left"
        editable[key] = dict(item, fragments=[dict(bbox=title["bbox"], translated_html=html, align=align)])
    number_columns = [blocks[key] for key, item in translations.items()
                      if item["role"] == "page_number" and
                      all(line["text"].strip().isdigit() for line in blocks[key]["lines"]
                          if line["text"].strip())]
    for key, item in list(editable.items()):
        if not item.get("fragments"):
            rows = _aligned_number_rows(blocks[key], item["translated_html"], number_columns)
            if rows:
                editable[key] = dict(item, fragments=rows)
    for key, item in list(editable.items()):
        if item["role"] == "body" and not item.get("fragments"):
            rows = _ruled_rows(blocks[key], item["translated_html"], dividers)
            if rows:
                editable[key] = dict(item, fragments=rows)
    protected = [_rect(line) + (-.15,-.15,.15,.15)
                 for key,item in translations.items() if item["role"]=="page_number"
                 for line in blocks[key]["lines"] if line["text"].strip()]
    redactions = 0
    for block_id, item in editable.items():
        targets = item.get("fragments") or blocks[block_id].get("lines") or [blocks[block_id]]
        for target in targets:
            rect = _rect(target)
            if rect.width <= 2 or rect.height <= 2:
                continue
            # Remove only glyphs. Transparent redaction retains the local
            # artwork, including gradients, diagram rules and tinted panels.
            band = fitz.Rect(rect)
            band.y0 += min(1.0, rect.height * 0.1)
            band.y1 -= min(1.0, rect.height * 0.1)
            for piece in _exclude_preserved(band, protected):
                page.add_redact_annot(piece, fill=False, cross_out=False)
                redactions += 1
    if redactions:
        page.apply_redactions(images=0, graphics=0, text=0)

    grouped: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for block_id, item in editable.items():
        if item.get("fragments"):
            continue
        grouped.setdefault(block_id if blocks[block_id].get("list_item") or blocks[block_id].get("marker") else item.get("layout_group", block_id), []).append((block_id, item))

    report: list[dict[str, Any]] = []
    rendered_extents: dict[str, float] = {}
    original_extents: dict[str, fitz.Rect] = {}
    previous_group_id: str | None = None
    for group_id, members in grouped.items():
        member_blocks = [blocks[block_id] for block_id, _ in members]
        role = members[0][1]["role"]
        if any(item["role"] != role for _, item in members):
            raise ValueError(f"Layout group {group_id} mixes typography roles")
        rects = [_rect(block) for block in member_blocks]
        target_rect = fitz.Rect(
            min(rect.x0 for rect in rects),
            min(rect.y0 for rect in rects),
            max(rect.x1 for rect in rects),
            max(rect.y1 for rect in rects),
        )
        original_rect = fitz.Rect(target_rect)
        style = page_style(member_blocks[0], role, members[0][1])
        flow_after = members[0][1].get("flow_after")
        flow_gap = float(members[0][1].get("flow_gap", 0.0))
        if not flow_after and auto_flow_max_gap is not None and previous_group_id:
            previous_rect = original_extents[previous_group_id]
            source_gap = original_rect.y0 - previous_rect.y1
            horizontal_overlap = max(
                0.0,
                min(original_rect.x1, previous_rect.x1)
                - max(original_rect.x0, previous_rect.x0),
            )
            overlap_ratio = horizontal_overlap / max(
                1.0, min(original_rect.width, previous_rect.width)
            )
            if -1.0 <= source_gap <= auto_flow_max_gap and overlap_ratio >= 0.55:
                flow_after = previous_group_id
                flow_gap = max(0.0, source_gap)
        if flow_after:
            if flow_after not in rendered_extents:
                raise ValueError(
                    f"Layout group {group_id} flows after unknown or later group {flow_after}"
                )
            target_rect.y0 = rendered_extents[flow_after] + flow_gap
            if target_rect.y0 >= target_rect.y1 - 2:
                raise ValueError(
                    f"Layout group {group_id} has no room after {flow_after}: {list(target_rect)}"
                )
        html = "".join(item["translated_html"].strip() for _, item in members)
        unit = member_blocks[0]
        if unit.get("note_label"):
            # The original label is still painted beside the translated note.
            label = re.escape(unit["note_label"].strip())
            html = re.sub(rf"^(?:<(sup|b|strong)>\s*{label}\s*</\1>\s*|{label}(?:[.)、]\s*|\s+))", "", html)
        if unit.get("list_item") or unit.get("marker"):
            from html import escape
            prefix = escape(unit["marker"]) + "&#160;" if unit.get("marker") else ""
            indent = unit["hanging_indent"]
            html = (f'<div style="margin-left:{indent}pt;text-indent:-{indent}pt">'
                    f'{prefix}{html}</div>')
        if (
            html.startswith("<div class='speaker'>")
            and html.endswith("</div>")
            and target_rect.width < 180
        ):
            center_x = (target_rect.x0 + target_rect.x1) / 2
            target_rect.x0 = max(page.rect.x0, center_x - 90)
            target_rect.x1 = min(page.rect.x1, center_x + 90)
        first_line_indent_em = members[0][1].get("first_line_indent_em")
        if (
            first_line_indent_em is None
            and role in {"body", "interview"}
            and style.align == "left"
            and "class='speaker'" not in html
        ):
            first_lines = member_blocks[0].get("lines", [])
            if first_lines:
                line_box = first_lines[0]["bbox"]
                line_x0 = line_box["x0"] if isinstance(line_box, dict) else line_box[0]
                if line_x0 - original_rect.x0 >= 8.0:
                    first_line_indent_em = (line_x0 - original_rect.x0) / (style.size * style_scale)
        if first_line_indent_em:
            html = (
                f"<div class='first-line-indent' style='text-indent: "
                f"{float(first_line_indent_em):g}em'>{html}</div>"
            )
        source_text = "".join(block["text"] for block in member_blocks)
        row = {
            "layout_group": group_id,
            "block_ids": [block_id for block_id, _ in members],
            "role": role,
            "bbox": {
                "x0": target_rect.x0,
                "y0": target_rect.y0,
                "x1": target_rect.x1,
                "y1": target_rect.y1,
            },
            "original_bbox": {
                "x0": original_rect.x0,
                "y0": original_rect.y0,
                "x1": original_rect.x1,
                "y1": original_rect.y1,
            },
            "flow_after": flow_after,
            "flow_gap": flow_gap,
            "source_sha256": _sha256_text(source_text),
            "translation_sha256": _sha256_text(html),
        }
        if not html or target_rect.width <= 2 or target_rect.height <= 2:
            row.update({"status": "EMPTY_BLOCK_REMOVED", "scale": 1.0})
            rendered_extents[group_id] = target_rect.y0
        else:
            try:
                layout = _insert_translation(page, target_rect, html, role, archive, style_scale, style)
            except RuntimeError:
                if role != "running_header" or len(unit["lines"]) != 1:
                    raise
                # Running titles often occupy a much narrower source box than
                # their translation. Use vacant space on the same baseline.
                right = min(page.rect.x1-4, target_rect.x1+style.size*6)
                for other in blocks.values():
                    r = _rect(other)
                    if r.x0 >= target_rect.x1 and r.y0 < target_rect.y1 and r.y1 > target_rect.y0:
                        right = min(right,r.x0-2)
                if style.align == "center":
                    space = min(right-target_rect.x1, target_rect.x0-4)
                    # Bound the left expansion by occupied neighboring fields.
                    for other in blocks.values():
                        r = _rect(other)
                        if r.x1 <= target_rect.x0 and r.y0 < target_rect.y1 and r.y1 > target_rect.y0:
                            space = min(space,target_rect.x0-r.x1-2)
                    target_rect += (-max(0,space),0,max(0,space),0)
                elif style.align == "left" and right > target_rect.x1:
                    target_rect.x1 = right
                layout = _insert_translation(page, target_rect, html, role, archive, style_scale, style)
                row["bbox"].update(x0=target_rect.x0, x1=target_rect.x1)
            row.update(layout)
            rendered_bottom = target_rect.y1 - float(row["spare_height"])
            rendered_extents[group_id] = rendered_bottom
            row["rendered_bottom"] = round(rendered_bottom, 3)
        report.append(row)
        original_extents[group_id] = original_rect
        previous_group_id = group_id

    for block_id, item in editable.items():
        fragments = item.get("fragments")
        if not fragments:
            continue
        role = item["role"]
        for index, fragment in enumerate(fragments, start=1):
            target_rect = _rect(fragment)
            html = fragment["translated_html"].strip()
            source_text = fragment.get("source_text", "")
            row = {
                "layout_group": f"{block_id}:fragment_{index:02d}",
                "block_ids": [block_id],
                "role": role,
                "bbox": {
                    "x0": target_rect.x0,
                    "y0": target_rect.y0,
                    "x1": target_rect.x1,
                    "y1": target_rect.y1,
                },
                "source_sha256": _sha256_text(source_text),
                "translation_sha256": _sha256_text(html),
            }
            style = page_style(blocks[block_id], role, fragment)
            try:
                layout = _insert_translation(page, target_rect, html, role, archive, style_scale, style)
            except RuntimeError:
                if role != "running_header" or len(unit["lines"]) != 1:
                    raise
                # Running titles often occupy a much narrower source box than
                # their translation. Use vacant space on the same baseline.
                right = min(page.rect.x1-4, target_rect.x1+style.size*6)
                for other in blocks.values():
                    r = _rect(other)
                    if r.x0 >= target_rect.x1 and r.y0 < target_rect.y1 and r.y1 > target_rect.y0:
                        right = min(right,r.x0-2)
                if style.align == "center":
                    space = min(right-target_rect.x1, target_rect.x0-4)
                    # Bound the left expansion by occupied neighboring fields.
                    for other in blocks.values():
                        r = _rect(other)
                        if r.x1 <= target_rect.x0 and r.y0 < target_rect.y1 and r.y1 > target_rect.y0:
                            space = min(space,target_rect.x0-r.x1-2)
                    target_rect += (-max(0,space),0,max(0,space),0)
                elif style.align == "left" and right > target_rect.x1:
                    target_rect.x1 = right
                layout = _insert_translation(page, target_rect, html, role, archive, style_scale, style)
                row["bbox"].update(x0=target_rect.x0, x1=target_rect.x1)
            row.update(layout)
            report.append(row)
    return report


def _save_replace(document: fitz.Document, path: Path) -> None:
    temporary = path.with_name(f".{path.stem}.tmp.pdf")
    if temporary.exists():
        temporary.unlink()
    document.save(temporary, garbage=4, deflate=True)
    temporary.replace(path)


def build(
    source_pdf: Path,
    scenes_root: Path,
    benchmark_config: Path,
    translations_path: Path,
    output_dir: Path,
    cross_page_flows_path: Path,
) -> dict[str, Path]:
    config = _load_json(benchmark_config)
    translation_data = _load_json(translations_path)
    style_scale = float(config.get("style_scale", 1.0))
    auto_flow_max_gap = config.get("auto_flow_max_gap")
    if auto_flow_max_gap is not None:
        auto_flow_max_gap = float(auto_flow_max_gap)
    if translation_data.get("translation_status") != "FROZEN":
        raise ValueError("Translations must be FROZEN before layout generation")
    cross_page_results = validate_cross_page_flows(
        cross_page_flows_path,
        scenes_root,
        translation_data,
    )

    if "benchmark_pages" in config:
        page_numbers = [item["page_number"] for item in config["benchmark_pages"]]
    elif "page_range" in config:
        start = int(config["page_range"]["start"])
        end = int(config["page_range"]["end"])
        page_numbers = list(range(start, end + 1))
    else:
        raise ValueError("Config must contain benchmark_pages or page_range")
    source = fitz.open(source_pdf)
    english = fitz.open()
    chinese = fitz.open()
    archive, fonts = _make_archive()
    layout_pages = []

    for page_number in page_numbers:
        print(f"Rendering page {page_number}/{page_numbers[-1]}", flush=True)
        source_index = page_number - 1
        english.insert_pdf(source, from_page=source_index, to_page=source_index)
        chinese.insert_pdf(source, from_page=source_index, to_page=source_index)
        target_page = chinese[-1]
        scene = _load_json(scenes_root / f"page_{page_number:04d}.json")
        page_translations = translation_data["pages"][str(page_number)]
        try:
            with fitz.open() as trial:
                trial.insert_pdf(source, from_page=source_index, to_page=source_index)
                probe = localize_page(trial[0], source[source_index], scene, page_translations,
                                      archive, style_scale, auto_flow_max_gap)
            sizes = {}
            for row in probe:
                if row["role"] in {"body", "interview"} and "effective_font_size" in row:
                    nominal = row["preferred_font_size"]
                    fitted = math.floor(row["effective_font_size"] / style_scale * 100) / 100
                    sizes[nominal] = min(sizes.get(nominal, fitted), fitted)
            # MuPDF fits the entire HTML box in the probe, whereas final
            # layout sets the actual font size. Line wrapping can differ at
            # that boundary. Confirm the shared size before painting the PDF.
            for attempt in range(10):
                try:
                    with fitz.open() as trial:
                        trial.insert_pdf(source, from_page=source_index, to_page=source_index)
                        localize_page(trial[0], source[source_index], scene, page_translations,
                                      archive, style_scale, auto_flow_max_gap, sizes)
                    break
                except RuntimeError as err:
                    if "does not fit role=body " not in str(err) or attempt == 9:
                        raise
                    sizes = {nominal: math.floor(size*.98*100)/100 for nominal,size in sizes.items()}
                    if any(size < nominal/style_scale*ROLE_STYLES["body"].min_scale
                           for nominal,size in sizes.items()):
                        raise
            blocks = localize_page(
                    target_page,
                    source[source_index],
                    scene,
                    page_translations,
                    archive,
                    style_scale,
                    auto_flow_max_gap, sizes,
            )
        except RuntimeError as exc:
            raise RuntimeError(f"Page {page_number}: {exc}") from exc
        paint_outline_translations(target_page, scene,
            translation_data.get("outline_translations", {}).get(str(page_number), []),
            archive, _insert_translation,
            lambda rect: replace(ROLE_STYLES["cover_title"], align="center", size=rect.height*.66))
        layout_pages.append({"source_page_number": page_number, "blocks": blocks})

    output_dir.mkdir(parents=True, exist_ok=True)
    output_basename = config.get("output_basename", "paradoc")
    english_path = output_dir / f"{output_basename}-english.pdf"
    chinese_path = output_dir / f"{output_basename}-zh.pdf"
    comparison_path = output_dir / f"{output_basename}-interleaved.pdf"
    if page_numbers == list(range(1, source.page_count + 1)):
        # A full-book English output should be the original PDF byte for byte,
        # including metadata, links, and any optional-content structures.
        shutil.copy2(source_pdf, english_path)
    else:
        _save_replace(english, english_path)
    _save_replace(chinese, chinese_path)

    comparison = fitz.open()
    for index in range(len(page_numbers)):
        comparison.insert_pdf(english, from_page=index, to_page=index)
        comparison.insert_pdf(chinese, from_page=index, to_page=index)
    _save_replace(comparison, comparison_path)

    report = {
        "schema_version": "0.1.0",
        "translation_status": "FROZEN",
        "source_pdf": str(source_pdf.resolve()),
        "benchmark_order": page_numbers,
        "interleaving": "odd pages English; even pages Simplified Chinese",
        "fonts": fonts,
        "style_scale": style_scale,
        "cross_page_flows": cross_page_results,
        "pages": layout_pages,
    }
    report_filename = config.get("report_filename", "layout-report.json")
    (output_dir / report_filename).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    comparison.close()
    chinese.close()
    english.close()
    source.close()
    return {"english": english_path, "chinese": chinese_path, "comparison": comparison_path}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build frozen Chinese benchmark and interleaved comparison PDFs.")
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--scenes", type=Path, required=True)
    parser.add_argument("--benchmark-config", type=Path, required=True)
    parser.add_argument("--translations", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("output/pdf"))
    parser.add_argument("--cross-page-flows", type=Path, default=Path("config/cross_page_flows.json"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    outputs = build(
        args.source,
        args.scenes,
        args.benchmark_config,
        args.translations,
        args.output_dir,
        args.cross_page_flows,
    )
    print(json.dumps({name: str(path.resolve()) for name, path in outputs.items()}, indent=2))


if __name__ == "__main__":
    main()
