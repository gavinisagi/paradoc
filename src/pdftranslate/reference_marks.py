"""Conserve symbolic note references with corroborating note labels on this page."""

import re
from html import unescape

SYMBOLS = "●○†‡*◆◇▪▫"
RUN = re.compile(r"([" + re.escape(SYMBOLS) + r"])(?:[ \t]*\1)*")


def marks(text):
    return [re.sub(r"\s", "", m.group()) for m in RUN.finditer(text)]


def annotate_marks(blocks, book_labels=()):
    labels = set(book_labels) | {
        m for b in blocks if b.get("preserve_glyphs") for m in marks(b["text"])
    }
    if not labels:
        return
    for block in blocks:
        if not block.get("preserve_glyphs"):
            required = [m for m in marks(block["text"]) if m in labels]
            block["reference_alphabet"] = sorted({m[0] for m in labels})
            block["reference_marks"] = required


def reference_mismatch(block, html):
    expected = block.get("reference_marks", [])
    alphabet = set(block.get("reference_alphabet", (m[0] for m in expected)))
    if not alphabet:
        return False
    actual = marks(unescape(re.sub(r"<[^>]*>", "", html)))
    return [m for m in actual if m[0] in alphabet] != expected
