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

from .inspector import run
from .localizer import build


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def running_title_candidate(block, page_box):
    lines = block["lines"]
    box = block["bbox"]
    margin = page_box["height"] * 0.1
    in_margin = box["y1"] < page_box["y0"] + margin or box["y0"] > page_box["y1"] - margin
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


def workflow(source, root, visual_pages=None):
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root.parent) as temp:
            stage = Path(temp) / "task"
            manifest = run(source, stage, 6, 144, False)
            pages = {}
            running_titles = defaultdict(list)
            for number in range(1, manifest["source"]["page_count"] + 1):
                scene = read(stage / "native/pages" / f"page_{number:04d}.json")
                page = {}
                for block in scene["text_blocks"]:
                    if not block["text"].strip():
                        continue
                    entry = {"role": "body", "translated_html": ""}
                    page[block["id"]] = entry
                    candidate = running_title_candidate(block, scene["page_box"])
                    if candidate:
                        running_titles[candidate].append((number, entry))
                pages[str(number)] = page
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
    translations = root / "translations.json"
    data = read(translations)
    scenes = root / "native/pages"
    needs_review = []
    for number in range(1, manifest["source"]["page_count"] + 1):
        blocks = read(scenes / f"page_{number:04d}.json")["text_blocks"]
        ids = {b["id"] for b in blocks if b["text"].strip()}
        if not ids:
            needs_review.append(number)
        if data.get("translation_status") == "FROZEN":
            page = data["pages"][str(number)]
            for key in ids:
                if not page.get(key, {}).get("translated_html", "").strip():
                    raise ValueError(f"Missing translation on page {number}, block {key}")
    if data.get("translation_status") != "FROZEN":
        return {"status": "needs_translation", "translations": str(translations),
                "scenes": str(scenes), "pages_without_text": needs_review,
                "representative_pages": [p["page_number"] for p in manifest["benchmark_pages"]],
                "next": (
                    "先查代表页和版式变化页，按当前文档的栏、区域、阅读顺序和跨页重复元素识别结构。"
                    "模板角色是候选；核对后按原始页码和 block ID 写入译文。结合语义及行坐标确认分段、"
                    "续段、跨块标题和局部居中，对齐先看当前栏边界，满栏行不参与居中判断，短末行贴左则沿用左起点。以原文证据决定首行是否缩进。只将原文对应的强调映射到译词。"
                    "同一规则用于该文档中结构相同的区域；仅有页码或词面相同不足以套用版式。"
                    "核对数字、单位、脚注和表格对应关系。无文本页先区分插图、留白和需 OCR 的扫描正文。"
                    "记录存疑页码、block ID、冲突证据和需要用户回答的问题，继续处理其余页面。用户选页后在原命令末尾追加 --review-pages 和页码，纯文本会话也可转交图像路径供人查看。每批保存，完成后设置 translation_status 为 FROZEN 并重跑。"
                )}
    outputs = build(source, scenes, root / "book.json", translations, root / "output", root / "flows.json")
    return {"status": "built", "files": {k: str(v) for k, v in outputs.items()},
            "report": str(root / "output/layout-report.json"), "pages_without_text": needs_review,
            "next": "复核中文与交错版的页数、代表页排版和无文本页，再交付文件路径。"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--workspace", type=Path, help="Task directory (default: <pdf-stem>.paradoc beside input)")
    parser.add_argument("--review-pages", nargs="+", type=int, metavar="N",
                        help="Prepare optional local image previews for selected 1-based PDF pages")
    args = parser.parse_args()
    source = args.pdf.resolve()
    root = (args.workspace or source.with_suffix(".paradoc")).resolve()
    try:
        with redirect_stdout(sys.stderr):
            result = workflow(source, root, args.review_pages)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"ParaDoc: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
