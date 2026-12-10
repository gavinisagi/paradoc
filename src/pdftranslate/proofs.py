"""Generate bilingual review proofs and bind page verdicts to rendered pixels."""

import argparse
import hashlib
import json
from pathlib import Path

import pymupdf as fitz


def make_proofs(source, translation, folder):
    folder.mkdir(parents=True, exist_ok=True)
    evidence = []
    with fitz.open(source) as en, fitz.open(translation) as zh, fitz.open() as proof:
        if len(en) != len(zh) or not len(en):
            raise ValueError("Both inputs must have the same nonzero page count")
        for i, original in enumerate(en):
            w, h = original.rect.width, original.rect.height
            if original.rect != zh[i].rect:
                raise ValueError(f"Different page dimensions on PDF page {i + 1}")
            page = proof.new_page(width=w * 2 + 12, height=h + 20)
            page.insert_text((6, 14), f"PDF {i + 1}     |     EN / ZH", fontsize=9)
            for x, doc in ((0, en), (w + 12, zh)):
                page.show_pdf_page(fitz.Rect(x, 20, x + w, 20 + h), doc, i)
            pixels = page.get_pixmap(dpi=144, alpha=False)
            image = folder / f"page_{i + 1:04}.png"
            pixels.save(image)
            evidence.append(
                {
                    "page": i + 1,
                    "image": image.name,
                    "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                }
            )
        proof.save(folder / "bilingual.pdf", garbage=4, deflate=True)
    return evidence


def assess_pages(evidence, verdicts):
    # Old records become pending automatically when their proof changes.
    decisions = {(row["page"], row["sha256"]): row for row in verdicts}
    if len(decisions) != len(verdicts):
        raise ValueError("Duplicate decisions for one page and image")
    failed, pending = [], []
    for row in evidence:
        item = decisions.get((row["page"], row["sha256"]), {})
        status = item.get("status")
        if status == "fail" and item.get("evidence"):
            failed.append(row["page"])
        elif status != "pass" or not item.get("evidence"):
            pending.append(row["page"])
    total = len(evidence)
    return {
        "pages": total,
        "failed": failed,
        "pending": pending,
        "error_rate": None if pending else len(failed) / total,
        "below_five_percent": not pending and 20 * len(failed) < total,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("translation", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--verdicts", type=Path, help="JSON array of per-image decisions"
    )
    args = parser.parse_args()
    evidence = make_proofs(args.source, args.translation, args.folder)
    (args.folder / "images.json").write_text(json.dumps(evidence, indent=2))
    reviews = json.loads(args.verdicts.read_text()) if args.verdicts else []
    print(json.dumps(assess_pages(evidence, reviews), indent=2))
