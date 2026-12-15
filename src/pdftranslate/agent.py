"""Start or resume a file-based translation task for a terminal agent."""

import argparse
from collections import defaultdict
import hashlib
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as fitz

from .reference_marks import annotate_marks, marks, reference_mismatch
from .inspector import run
from .page_units import outlined_rows, page_units
from .localizer import build
from .routing import route_pages


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def running_title_candidate(block, page_box):
    lines = block["lines"]
    box = block["bbox"]
    margin = page_box["height"] * 0.1
    in_margin = box["y1"] < page_box["y0"] + margin or box["y0"] > page_box["y1"] - margin
    if in_margin and block.get("paired_field") and not block.get("preserve_glyphs"):
        return ("top" if box["y1"] < page_box["y0"] + margin else "bottom",
                " ".join(block["text"].split()))
    if in_margin and len(lines) == 2:
        first, second = lines
        same_row = abs(first["bbox"]["y0"] - second["bbox"]["y0"]) < 3
        has_folio = first["text"].strip().isdigit() != second["text"].strip().isdigit()
        gap = max(first["bbox"]["x0"], second["bbox"]["x0"]) - min(first["bbox"]["x1"], second["bbox"]["x1"])
        if same_row and has_folio and gap > page_box["width"] * 0.05:
            title = second if first["text"].strip().isdigit() else first
            return ("top" if box["y1"] < page_box["y0"] + margin else "bottom",
                    " ".join(title["text"].split()))
    return None


def review_pages(source, root, numbers):
    """Prepare local evidence for a caller that can actually read images."""
    selected = list(dict.fromkeys(numbers))
    previews = []
    with fitz.open(source) as document:
        if any(n < 1 or n > len(document) for n in selected):
            raise ValueError(f"Review pages must be between 1 and {len(document)}")
        for number in selected:
            scene = root / "native/pages" / f"page_{number:04d}.json"
            image = root / "benchmark_pages" / f"page_{number:04d}" / "original.png"
            if not image.exists():
                image = root / "review" / f"page_{number:04d}.png"
                image.parent.mkdir(exist_ok=True)
                document[number - 1].get_pixmap(dpi=144).save(image)
            previews.append({"page": number, "image": str(image), "scene": str(scene)})
    return {"status": "review_ready", "pages": previews,
            "next": "向用户提供原图路径、已有中文页路径和相关 block ID，并问一个具体问题。按用户已确认的决定只更新该页任务数据，去掉 --review-pages 重建并交付前后对照。"}


def workflow(source, root, visual_pages=None, routed=False):
    if source.suffix.lower() == ".epub":
        from . import epub
        if visual_pages or routed:
            raise ValueError("Page-based review options require PDF input")
        return epub.workflow(source, root)
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root.parent) as temp:
            stage = Path(temp) / "task"
            manifest = run(source, stage, 6, 144, False)
            (stage / "units").mkdir()
            pages = {}
            running_titles = defaultdict(list)
            note_labels = set()
            for number in range(1, manifest["source"]["page_count"] + 1):
                scene = read(stage / "native/pages" / f"page_{number:04d}.json")
                scene = page_units(scene)
                scene["outline_candidates"] = outlined_rows(scene)
                write(stage / "units" / f"page_{number:04d}.json", scene)
                page = {}
                for block in scene["text_blocks"]:
                    if block.get("preserve_glyphs"):
                        note_labels.update(marks(block["text"]))
                    if not block["text"].strip():
                        continue
                    entry = {"role": "body", "translated_html": ""}
                    if block.get("preserve_glyphs"):
                        entry.update(role="page_number", translated_html=block["text"].strip())
                    if block.get("centered_label"):
                        entry["align"] = "center"
                    if block.get("display_title"):
                        entry.update(role="chapter_title", align="center")
                    page[block["id"]] = entry
                    candidate = running_title_candidate(block, scene["page_box"])
                    if candidate:
                        running_titles[candidate].append((number, entry))
                pages[str(number)] = page
            if note_labels:
                for path in (stage / "units").glob("page_*.json"):
                    scene = read(path)
                    annotate_marks(scene["text_blocks"], note_labels)
                    write(path, scene)
            for matches in running_titles.values():
                if len({number for number, _ in matches}) >= 2:
                    for _, entry in matches:
                        entry["role"] = "running_header"
            write(stage / "translations.json", {"translation_status": "DRAFT", "pages": pages})
            write(stage / "flows.json", {"flows": []})
            write(stage / "book.json", {"page_range": {"start": 1, "end": len(pages)}})
            stage.rename(root)
    manifest = read(root / "native/manifest.json")
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != manifest["source"]["sha256"]:
            raise ValueError("Source PDF changed. Choose a new --workspace.")
    if visual_pages:
        return review_pages(source, root, visual_pages)
    routing = {}
    selected = []
    if routed:
        decisions = route_pages(root, manifest)
        selected = [row["page"] for row in decisions if row["route"] == "visual"]
        routing = {"routing": decisions, "visual_review": []}
        if selected:
            routing["visual_review"] = review_pages(source, root, selected)["pages"]
    translations = root / "translations.json"
    data = read(translations)
    scenes = root / "units" if (root / "units").exists() else root / "native/pages"
    needs_review = []
    joined_words = []
    for number in range(1, manifest["source"]["page_count"] + 1):
        blocks = read(scenes / f"page_{number:04d}.json")["text_blocks"]
        for left, right in zip(blocks, blocks[1:]):
            tail = left["text"].rstrip()
            head = right["text"].lstrip()
            if tail.endswith(("-", "­")) and head[:1].islower():
                joined_words.append({"page": number, "blocks": [left["id"], right["id"]],
                                     "boundary": [tail[-48:], head[:48]]})
        ids = {b["id"] for b in blocks if b["text"].strip()}
        if not ids:
            needs_review.append(number)
        if data.get("translation_status") == "FROZEN":
            page = data["pages"][str(number)]
            for key in ids:
                if not page.get(key, {}).get("translated_html", "").strip():
                    raise ValueError(f"Missing translation on page {number}, block {key}")
            for block in blocks:
                if block["id"] in page and reference_mismatch(block,page[block["id"]]["translated_html"]):
                    raise ValueError(f"Page {number}, {block['id']}: preserve the inline note references "
                                     f"{block['reference_marks']} at their translated phrases")
    if data.get("translation_status") != "FROZEN":
        return {**routing, "status": "needs_translation", "translations": str(translations),
                "scenes": str(scenes), "pages_without_text": needs_review,
                "possible_split_words": joined_words,
                "representative_pages": [p["page_number"] for p in manifest["benchmark_pages"]],
                "next": (
                    "模型只负责翻译。按原页和 block ID 填译文。有 marker 的单元只翻译 text 正文，编号和条目换行由程序恢复。保留 preserve_glyphs 的预填值；note_label 已单独排印，reference_marks 要随对应译句保留。保留强调、脚注和分段，"
                    "核对 possible_split_words 中的跨块断词与跨页续句。逐批保存，完成后设置 "
                    "translation_status 为 FROZEN 并重跑同一命令。"
                )}
    outputs = build(source, scenes, root / "book.json", translations, root / "output", root / "flows.json")
    if selected:
        with fitz.open(outputs["chinese"]) as chinese:
            config = read(root / "book.json")
            if "benchmark_pages" in config:
                numbers = [item["page_number"] for item in config["benchmark_pages"]]
            else:
                bounds = config["page_range"]
                numbers = range(bounds["start"], bounds["end"] + 1)
            indices = {number: index for index, number in enumerate(numbers)}
            for item in routing["visual_review"]:
                index = indices.get(item["page"])
                if index is not None:
                    path = root / "review" / f"translated_{item['page']:04d}.png"
                    path.parent.mkdir(exist_ok=True)
                    chinese[index].get_pixmap(dpi=144).save(path)
                    item["translated_image"] = str(path)
    return {**routing, "status": "built", "files": {k: str(v) for k, v in outputs.items()},
            "report": str(root / "output/layout-report.json"), "pages_without_text": needs_review,
            "next": ("按 visual_review 逐页对照原图与译图，记录通过或具体问题。无视觉能力时交给人。" if selected else "核对产物页数，交付路径与无文本页清单。")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", type=Path, help="English PDF or reflowable EPUB")
    parser.add_argument("--workspace", type=Path, help="Task directory (default: <document-stem>.paradoc beside input)")
    parser.add_argument("--review-pages", nargs="+", type=int, metavar="N",
                        help="Prepare optional local image previews for selected 1-based PDF pages")
    parser.add_argument("--workflow", choices=("standard", "routed"), default="standard")
    args = parser.parse_args()
    source = args.document.resolve()
    root = (args.workspace or source.with_suffix(".paradoc")).resolve()
    try:
        with redirect_stdout(sys.stderr):
            result = workflow(source, root, args.review_pages, args.workflow == "routed")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"ParaDoc: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
