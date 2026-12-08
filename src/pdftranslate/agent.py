"""Start or resume a file-based translation task for a terminal agent."""

import argparse
import hashlib
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from .inspector import run
from .localizer import build


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def workflow(source, root):
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root.parent) as temp:
            stage = Path(temp) / "task"
            manifest = run(source, stage, 6, 144, False)
            pages = {}
            for number in range(1, manifest["source"]["page_count"] + 1):
                scene = read(stage / "native/pages" / f"page_{number:04d}.json")
                pages[str(number)] = {
                    block["id"]: {"role": "body", "translated_html": ""}
                    for block in scene["text_blocks"] if block["text"].strip()
                }
            write(stage / "translations.json", {"translation_status": "DRAFT", "pages": pages})
            write(stage / "flows.json", {"flows": []})
            write(stage / "book.json", {"page_range": {"start": 1, "end": len(pages)}})
            stage.rename(root)
    manifest = read(root / "native/manifest.json")
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != manifest["source"]["sha256"]:
            raise ValueError("Source PDF changed. Choose a new --workspace.")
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
                "next": "先核对代表页，再从 scenes 逐页读取原文，按相同页码和 block ID 填写简体中文 translated_html，选择 body、heading、caption、footnote 或 page_number。跨页段先连读再切分。批次完成即保存。检查无文本页是否需要 OCR；如需 OCR 请报告。校对完整后将 translation_status 改为 FROZEN，重新运行原命令。"}
    outputs = build(source, scenes, root / "book.json", translations, root / "output", root / "flows.json")
    return {"status": "built", "files": {k: str(v) for k, v in outputs.items()},
            "report": str(root / "output/layout-report.json"), "pages_without_text": needs_review,
            "next": "复核中文与交错版的页数、代表页排版和无文本页，再交付文件路径。"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--workspace", type=Path, help="Task directory (default: <pdf-stem>.paradoc beside input)")
    args = parser.parse_args()
    source = args.pdf.resolve()
    root = (args.workspace or source.with_suffix(".paradoc")).resolve()
    try:
        with redirect_stdout(sys.stderr):
            result = workflow(source, root)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"ParaDoc: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
