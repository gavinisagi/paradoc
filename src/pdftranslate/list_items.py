"""Reconstruct local list items from consecutive labels and line geometry."""
from collections import defaultdict
import re

LABEL = re.compile(r"^\s*(\(?([0-9]{1,3}|[a-zA-Z]|[ivxlcdm]+|[IVXLCDM]+)[.)])\s+(\S.*)$")

BARE_ROMAN = re.compile(r"^\s*(([ivxlcdm]+|[IVXLCDM]+))\s+(\S.*)$")
ROMAN = re.compile(r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")
VALUES = dict(I=1, V=5, X=10, L=50, C=100, D=500, M=1000)


def ordinal_values(token, bare):
    if token.isdigit():
        yield "digit", int(token)
        return
    case = "upper" if token.isupper() else "lower"
    if len(token) == 1 and not bare:
        yield case, ord(token)
    roman = token.upper()
    if ROMAN.fullmatch(roman):
        digits = [VALUES[c] for c in roman]
        yield "roman_" + case, sum(-a if a < b else a for a, b in zip(digits, digits[1:] + [0]))


def hanging_starts(rows):
    """Match neighboring hanging paragraphs with the same two horizontal anchors."""
    starts = set()
    previous = None
    for i in range(len(rows) - 1):
        line, following = rows[i][1], rows[i + 1][1]
        box, nxt = line["bbox"], following["bbox"]
        height = box["height"]
        if (not line["text"].strip() or not following["text"].strip()
                or line.get("direction", [1, 0]) != [1, 0]
                or following.get("direction", [1, 0]) != [1, 0]
                or not 0 < nxt["y0"] - box["y0"] < 1.65 * height
                or not 0.4 * height < nxt["x0"] - box["x0"] < 4 * height):
            continue
        if (i and rows[i-1][0] is rows[i][0] and rows[i][0] is not rows[i+1][0]
                and abs(rows[i-1][1]["bbox"]["x0"] - box["x0"]) <= 2):
            # The last line of a paragraph followed by an indented first
            # line in the next block is the reverse of a hanging list item.
            continue
        if previous is not None:
            j, outer, inner = previous
            middle = [row[1]["bbox"] for row in rows[j + 1:i]]
            tol = max(1.5, height * 0.2)
            if (middle and abs(box["x0"] - outer) <= tol and abs(nxt["x0"] - inner) <= tol
                    and all(abs(b["x0"] - inner) <= tol for b in middle)
                    and all(0 < rows[k][1]["bbox"]["y0"] - rows[k-1][1]["bbox"]["y0"]
                            <= height * 3 for k in range(j + 1, i + 1))):
                starts.update((j, i))
        previous = i, box["x0"], nxt["x0"]
    return starts


def item_scene(scene):
    rows = [(block, line) for block in scene["text_blocks"] for line in block["lines"]]
    groups = defaultdict(list)
    candidates = {}
    for i, (_, line) in enumerate(rows):
        match = LABEL.match(line["text"])
        bare = match is None
        match = match or BARE_ROMAN.match(line["text"])
        if not match or line.get("direction", [1, 0]) != [1, 0]:
            continue
        label, token, _ = match.groups()
        for kind, value in ordinal_values(token, bare):
            key = (kind, label.replace(token, "#"), round(line["bbox"]["x0"] / 2))
            groups[key].append((i, value))
            candidates[i] = match
    geometric = hanging_starts(rows)
    starts = set()
    for seq in groups.values():
        for (i, a), (j, b) in zip(seq, seq[1:]):
            first, second = rows[i][1]["bbox"], rows[j][1]["bbox"]
            if (b == a + 1 and 0 < second["y0"] - first["y0"] <=
                    max(first["height"], second["height"]) * (j - i + 2)):
                starts.update((i, j))
    # Bare "I" also starts ordinary English sentences. Only confirmed
    # sequences may use an unpunctuated label or interrupt a continuation.
    candidates = {i: m for i, m in candidates.items() if i in starts or m.re is LABEL}
    starts.update(geometric)
    if not starts:
        return scene
    # A parent may occur only once on this page. Require its continuation
    # to align with a confirmed child list in the same column.
    child_edges = [rows[j][1]["bbox"]["x0"] for j in starts]
    for i in candidates.keys() - starts:
        if i + 1 == len(rows):
            continue
        box, following = rows[i][1]["bbox"], rows[i + 1][1]["bbox"]
        if (0 < following["y0"] - box["y0"] < 1.65 * box["height"]
                and 0.25 * box["height"] < following["x0"] - box["x0"] < 4 * box["height"]
                and any(abs(edge - following["x0"]) <= 2 for edge in child_edges)):
            starts.add(i)
    owners = {}
    for i in sorted(starts):
        if rows[i][0].get("preserve_glyphs"):
            continue
        owners[i] = i
        first = rows[i][1]["bbox"]
        for j in range(i + 1, len(rows)):
            _, line = rows[j]
            box = line["bbox"]
            prev = rows[j - 1][1]["bbox"]
            if (j in starts or j in candidates or rows[j][0].get("preserve_glyphs") or not line["text"].strip()
                    or not 0 < box["y0"] - prev["y0"] < prev["height"] * 1.65
                    or not first["height"] * 0.25 < box["x0"] - first["x0"] < first["height"] * 4):
                break
            owners[j] = i
    parts = []
    for i, (block, line) in enumerate(rows):
        key = ("item", owners[i]) if i in owners else ("text", block["id"])
        if not parts or parts[-1][0] != key:
            parts.append((key, []))
        parts[-1][1].append(i)
    rebuilt = []
    for (kind, _), indices in parts:
        i = indices[0]
        block = rows[i][0]
        lines = [rows[j][1] for j in indices]
        if kind == "text" and len(lines) == len(block["lines"]):
            rebuilt.append(block)
            continue
        boxes = [line["bbox"] for line in lines]
        bbox = {k: fn(b[k] for b in boxes) for k, fn in
                (("x0", min), ("y0", min), ("x1", max), ("y1", max))}
        bbox.update(width=bbox["x1"] - bbox["x0"], height=bbox["y1"] - bbox["y0"])
        unit = dict(block, id=f"{block['id']}_{kind}_{i}", bbox=bbox, lines=lines,
                    source_blocks=list(dict.fromkeys(rows[j][0]["id"] for j in indices)))
        words = [line["text"].strip() for line in lines]
        if kind == "item":
            unit["list_item"] = True
            if i in candidates:
                unit["marker"], _, words[0] = candidates[i].groups()
            else:
                # The hanging shape establishes the item. Only detach a compact
                # non-word label; keep ordinary opening words in the translation.
                prefix = re.match(r"^(\S{1,5})\s+(.+)$", words[0])
                if prefix and not any(c.isalnum() for c in prefix[1]):
                    unit["marker"], words[0] = prefix.groups()
            unit["hanging_indent"] = boxes[1]["x0"] - boxes[0]["x0"] if len(boxes) > 1 else 0
        unit["text"] = "\n".join(words)
        rebuilt.append(unit)
    return dict(scene, text_blocks=rebuilt)
