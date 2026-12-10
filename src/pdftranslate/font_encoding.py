"""Resolve named alternate digits in simple-font encodings for text extraction."""

import re

DIGITS = "zero one two three four five six seven eight nine".split()


def repair_extraction_fonts(document):
    """Update an in-memory inspection document only. Never save the input PDF."""
    fonts = {record[0] for page in document for record in page.get_fonts()}
    repaired = []
    for font in sorted(fonts):
        if not font:
            continue
        kind, differences = document.xref_get_key(font, "Encoding/Differences")
        cmap_kind, ref = document.xref_get_key(font, "ToUnicode")
        if kind != "array" or cmap_kind != "xref":
            continue
        code = 0
        mapping = {}
        for token in re.findall(r"/[^/\s\[\]]+|\d+", differences):
            if token.isdigit():
                code = int(token)
                continue
            base, _, suffix = token[1:].partition(".")
            if suffix and 0 <= code <= 255:
                if base in DIGITS:
                    mapping[code] = str(DIGITS.index(base))
                elif "_" in base and all(
                    len(c) == 1 and c.isascii() and c.isalpha() for c in base.split("_")
                ):
                    mapping[code] = base.replace("_", "")
            code += 1
        if not mapping:
            continue
        cmap = document.xref_stream(int(ref.split()[0]))
        if cmap is None or b"endcmap" not in cmap:
            continue
        overrides = [
            f"<{c:02X}><{v.encode('utf-16-be').hex()}>" for c, v in mapping.items()
        ]
        patch = (
            f"{len(mapping)} beginbfchar\n" + "\n".join(overrides) + "\nendbfchar\n"
        ).encode()
        # Multiple subsets may share one bad CMap; isolate each override.
        dest = document.get_new_xref()
        document.update_object(dest, "<<>>")
        document.update_stream(dest, cmap.replace(b"endcmap", patch + b"endcmap", 1))
        document.xref_set_key(font, "ToUnicode", f"{dest} 0 R")
        repaired.append(font)
    return repaired
