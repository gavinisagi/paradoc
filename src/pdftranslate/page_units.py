"""Recover independently placed labels before presenting text to the translator."""

import re

import pymupdf as fitz

from .inspector import _rect
from .list_items import item_scene
from .reference_marks import annotate_marks


def regroup(block, lines, suffix):
    rect = fitz.Rect(
        lines[0]["bbox"].get("x0"),
        lines[0]["bbox"]["y0"],
        lines[0]["bbox"]["x1"],
        lines[0]["bbox"]["y1"],
    )
    for line in lines[1:]:
        r = line["bbox"]
        rect |= fitz.Rect(r["x0"], r["y0"], r["x1"], r["y1"])
    return dict(
        block,
        id=block["id"] + suffix,
        lines=lines,
        bbox=_rect(rect),
        text="\n".join(line["text"].strip() for line in lines),
    )


def separate_columns(block):
    """Split fields sharing a baseline but separated by visible column gaps."""
    lines = [line for line in block["lines"] if line["text"].strip()]
    if len(lines) < 2:
        return [block]
    rows = [line["bbox"] for line in lines]

    def side_by_side(a, b):
        height = min(a["height"], b["height"])
        return abs(a["y1"] - b["y1"]) < max(1.5, height * 0.18) and max(
            a["x0"], b["x0"]
        ) - min(a["x1"], b["x1"]) > max(3, height * 0.48)

    labels = [
        i for i, line in enumerate(lines) if any(ch.isalpha() for ch in line["text"])
    ]
    if not any(
        side_by_side(rows[i], rows[j])
        for pos, i in enumerate(labels)
        for j in labels[pos + 1 :]
    ):
        return [block]
    # Group vertically adjacent lines only when their horizontal ranges
    # overlap. Preserve each group's original reading order.
    groups = []
    for line in lines:
        rect = line["bbox"]
        related = []
        for i, group in enumerate(groups):
            for other in group:
                box = other["bbox"]
                overlap = min(rect["x1"], box["x1"]) - max(rect["x0"], box["x0"])
                gap = max(rect["y0"] - box["y1"], box["y0"] - rect["y1"], 0)
                if (
                    overlap > min(rect["width"], box["width"]) * 0.4
                    and gap <= max(rect["height"], box["height"]) * 0.65
                ):
                    related.append(i)
                    break
        if not related:
            groups.append([line])
        else:
            group = groups[related[0]]
            for i in reversed(related[1:]):
                group.extend(groups.pop(i))
            group.append(line)
    if len(groups) == 1:
        return [block]
    folio = any(len(g) == 1 and g[0]["text"].strip().isdigit() for g in groups)
    return [
        dict(regroup(block, g, f"_col{i}"), paired_field=folio)
        for i, g in enumerate(groups)
    ]


def split_display_lead(block):
    """Isolate a centered, typographically distinct heading above its column."""
    lines = [l for l in block["lines"] if l["text"].strip()]
    for i in range(1, min(len(lines), 5)):
        head = lines[:i]
        body = lines[i:]
        a = body[0]["bbox"]
        if a["width"] < 65:
            continue
        x0 = min(l["bbox"]["x0"] for l in body)
        x1 = max(l["bbox"]["x1"] for l in body)
        axis = (x0 + x1) / 2
        labels = [
            l
            for l in head
            if abs((l["bbox"]["x0"] + l["bbox"]["x1"]) / 2 - axis) < 4
            and l["bbox"]["width"] < 0.72 * (x1 - x0)
        ]
        if not labels or max(l["bbox"]["y0"] for l in head) >= a["y0"] - 3:
            continue
        if abs(labels[0]["spans"][0]["size"] - body[0]["spans"][0]["size"]) < 0.8:
            continue
        markers = [l for l in head if l not in labels]
        if any(
            len(l["text"].strip()) > 6
            or abs(l["bbox"]["y0"] - labels[0]["bbox"]["y0"]) > 2
            for l in markers
        ):
            continue
        parts = [
            dict(regroup(block, [l], f"_symbol{j}"), preserve_glyphs=True)
            for j, l in enumerate(markers)
        ]
        parts.append(dict(regroup(block, labels, "_display"), centered_label=True))
        parts.append(regroup(block, body, "_body"))
        return parts
    return [block]


def internal_display_groups(block):
    """Split inset, different-size title runs from the prose surrounding them."""
    lines = [line for line in block["lines"] if line["text"].strip()]
    if len(lines) < 3:
        return [block]
    left = min(l["bbox"]["x0"] for l in lines)
    right = max(l["bbox"]["x1"] for l in lines)
    width = right - left
    full = [
        l
        for l in lines
        if l["bbox"]["width"] > 0.8 * width and len(l["text"].strip()) >= 20
    ]
    if width < 80 or len(full) < 2:
        return [block]
    sizes = sorted(l["spans"][0]["size"] for l in full)
    nominal = sizes[len(sizes) // 2]
    selected = []
    for l in lines:
        r = l["bbox"]
        selected.append(
            min(r["x0"] - left, right - r["x1"]) > width * 0.09
            and abs(r["x0"] + r["x1"] - left - right) < 8
            and abs(l["spans"][0]["size"] - nominal) >= 0.8
        )
    if not any(selected):
        return [block]
    result = []
    start = 0
    for i in range(1, len(lines) + 1):
        if i < len(lines) and selected[i] == selected[start]:
            continue
        chunk = lines[start:i]
        # Labels on the same baseline may include a separate marginal ordinal.
        if selected[start] and result:
            prior = result[-1]
            previous = prior["lines"][-1]
            if (
                len(previous["text"].strip()) <= 6
                and abs(previous["bbox"]["y0"] - chunk[0]["bbox"]["y0"]) <= 2
                and previous["bbox"]["x1"] < chunk[0]["bbox"]["x0"]
            ):
                result.pop()
                if len(prior["lines"]) > 1:
                    result.append(regroup(prior, prior["lines"][:-1], ""))
                result.append(
                    dict(
                        regroup(block, [previous], f"_symbol{start}"),
                        preserve_glyphs=True,
                    )
                )
        part = regroup(block, chunk, f"_run{start}")
        if selected[start]:
            part["centered_label"] = True
        result.append(part)
        start = i
    return result


def joined_continuations(blocks):
    """Reconnect adjacent text boxes only where a sentence visibly continues."""
    result = []
    for block in blocks:
        if result and not (
            block.get("preserve_glyphs")
            or block.get("paired_field")
            or block.get("centered_label")
            or block.get("display_title")
        ):
            prior = result[-1]
            old = [l for l in prior["lines"] if l["text"].strip()]
            new = [l for l in block["lines"] if l["text"].strip()]
            if len(old) >= 2 and new and not prior.get("preserve_glyphs"):
                last, first = old[-1], new[0]
                a, b = last["bbox"], first["bbox"]
                expected = (
                    last["spans"][0]["origin"][1] - old[-2]["spans"][0]["origin"][1]
                )
                step = first["spans"][0]["origin"][1] - last["spans"][0]["origin"][1]
                ending = last["text"].rstrip()
                initial = first["text"].lstrip()
                if (
                    expected > 2
                    and abs(step - expected) < 1.8
                    and abs(a["x0"] - b["x0"]) < 3
                    and abs(last["spans"][0]["size"] - first["spans"][0]["size"]) < 0.7
                    and ending
                    and ending[-1] not in ".?!:;”’)]"
                    and initial
                    and initial[0].islower()
                ):
                    result[-1] = regroup(prior, old + new, "")
                    continue
        result.append(block)
    return result


def page_units(scene):
    blocks = [
        part
        for b in scene["text_blocks"]
        for region in split_display_lead(b)
        for group in internal_display_groups(region)
        for part in separate_columns(group)
    ]
    # Preserve numeric columns and independent folios as source glyphs.
    number_rows = [
        line["bbox"]
        for b in blocks
        if b["text"].strip() and all(l["text"].strip().isdigit() for l in b["lines"])
        for line in b["lines"]
    ]
    result = []
    for b in blocks:
        lines = [l for l in b["lines"] if l["text"].strip()]
        if not lines:
            continue
        # Axis tick values are already bilingual. An adjacent axis caption
        # can belong to the same PDF text block as several independent ticks.
        numeric = [
            l
            for l in lines
            if re.fullmatch(r"[−+-]?\d+(?:[.,]\d+)?%?", l["text"].strip())
        ]
        captions = [l for l in lines if l not in numeric]
        if len(numeric) >= 2 and len(captions) == 1:
            tick = numeric[0]["bbox"]
            horizontal = all(abs(l["bbox"]["y0"] - tick["y0"]) < 1.5 for l in numeric)
            vertical = all(abs(l["bbox"]["x0"] - tick["x0"]) < 1.5 for l in numeric)
            if horizontal or vertical:
                result.extend(
                    dict(regroup(b, [l], f"_tick{i}"), preserve_glyphs=True)
                    for i, l in enumerate(numeric)
                )
                result.append(regroup(b, captions, "_axis_label"))
                continue
        if all(
            re.fullmatch(r"[−+-]?\d+(?:[.,]\d+)?[kKMBTG]", l["text"].strip())
            for l in lines
        ):
            result.append(dict(b, preserve_glyphs=True))
            continue
        if all(re.fullmatch(r"[\d\s.,%$€£+−–-]+", l["text"].strip()) for l in lines):
            result.append(dict(b, preserve_glyphs=True))
            continue
        if len(lines) == 2 and any(l["text"].strip().isdigit() for l in lines):
            a, c = [l["bbox"] for l in lines]
            if (
                abs(a["y0"] - c["y0"]) < 2
                and max(a["x0"], c["x0"]) - min(a["x1"], c["x1"])
                > scene["page_box"]["width"] * 0.05
            ):
                for i, l in enumerate(lines):
                    result.append(
                        dict(
                            regroup(b, [l], f"_field{i}"),
                            paired_field=True,
                            preserve_glyphs=l["text"].strip().isdigit(),
                        )
                    )
                continue
        if len(lines) > 1 and all(
            any(
                abs(r["y0"] - l["bbox"]["y0"]) < 2 and r["x0"] > l["bbox"]["x1"] + 4
                for r in number_rows
            )
            for l in lines
        ):
            result.extend(regroup(b, [l], f"_row{i}") for i, l in enumerate(lines))
            continue
        # A numeral inside a stroked box can share a PDF block with the
        # following title. Test the glyph baseline (some fonts include newlines).
        first = lines[0]
        if len(lines) > 1 and first["text"].strip().isdigit():
            x, y = first["spans"][0]["origin"]
            framed = any(
                d["type"] in ("s", "fs")
                and d["bbox"]["x0"] <= x <= d["bbox"]["x1"]
                and d["bbox"]["y0"] < y <= d["bbox"]["y1"] < lines[1]["bbox"]["y0"]
                and d["bbox"]["width"] < scene["page_box"]["width"] * 0.2
                for d in scene["vector_drawings"]
            )
            if framed:
                result.append(dict(regroup(b, [first], "_badge"), preserve_glyphs=True))
                result.append(dict(regroup(b, lines[1:], "_title"), display_title=True))
                continue
        # A note label can precede only the first line of a footnote,
        # with continuation lines returning to the numeral's left edge.
        marker = first["text"].strip()
        symbolic = bool(marker) and all(ch in "●○•◦◆◇▪▫*†‡ " for ch in marker)
        if (
            len(lines) > 1
            and (marker.isdecimal() or symbolic)
            and not any(
                l["text"].strip().isdecimal() or l["text"].strip() == marker
                for l in lines[1:]
            )
        ):
            a, c = first["bbox"], lines[1]["bbox"]
            same_row = (
                abs((a["y0"] + a["y1"] - c["y0"] - c["y1"]) / 2) < c["height"] * 0.45
            )
            if same_row and a["x1"] + 2 < c["x0"]:
                result.append(
                    dict(regroup(b, [first], "_note_number"), preserve_glyphs=True)
                )
                result.append(
                    dict(regroup(b, lines[1:], "_note_text"), note_label=marker)
                )
                continue
        result.append(b)
    merged = []
    for b in result:
        if merged and merged[-1].get("display_title"):
            prior = merged[-1]
            a, c = prior["bbox"], b["bbox"]
            if (
                abs(a["x0"] + a["x1"] - c["x0"] - c["x1"]) < 12
                and -5 <= c["y0"] - a["y1"] <= 6
            ):
                merged[-1] = regroup(prior, prior["lines"] + b["lines"], "")
                continue
        merged.append(b)
    prepared = item_scene(dict(scene, text_blocks=joined_continuations(merged)))
    annotate_marks(prepared["text_blocks"])
    return prepared


def outlined_rows(scene):
    """Offer possible outlined lettering for transcription; preserve until confirmed."""
    paths = [
        d
        for d in scene.get("vector_drawings", [])
        if d["type"] == "f"
        and d["item_count"] >= 5
        and d["bbox"]["height"] > scene["page_box"]["height"] * 0.022
        and d["bbox"]["width"] > 2
    ]
    clusters = []
    for d in sorted(paths, key=lambda v: v["bbox"]["x0"]):
        b = d["bbox"]
        mid = (b["y0"] + b["y1"]) / 2
        for group in clusters:
            last = group[-1]["bbox"]
            if (
                abs(mid - (last["y0"] + last["y1"]) / 2) < 0.18 * b["height"]
                and 0.55 < b["height"] / last["height"] < 1.8
                and -0.7 * b["height"] < b["x0"] - last["x1"] < 0.8 * b["height"]
            ):
                group.append(d)
                break
        else:
            clusters.append([d])
    rows = []
    for group in clusters:
        if len(group) < 4:
            continue
        boxes = [d["bbox"] for d in group]
        rect = fitz.Rect(
            min(b["x0"] for b in boxes),
            min(b["y0"] for b in boxes),
            max(b["x1"] for b in boxes),
            max(b["y1"] for b in boxes),
        )
        if rect.width < 1.6 * rect.height:
            continue
        rows.append(_rect(rect))
    return sorted(rows, key=lambda b: b["y0"])
