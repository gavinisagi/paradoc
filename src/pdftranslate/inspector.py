from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import pymupdf as fitz

from .paint_color import recover_pattern_text_colors


@dataclass(frozen=True)
class PageMetrics:
    page_number: int
    width: float
    height: float
    text_chars: int
    text_blocks: int
    image_blocks: int
    vector_drawings: int
    fonts: int
    max_font_size: float
    min_font_size: float
    small_text_chars_near_bottom: int
    x_bands: int

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def _round(value: float | int | None, digits: int = 3) -> float | int | None:
    return round(value, digits) if isinstance(value, float) else value


def _rect(values: Iterable[float]) -> dict[str, float]:
    x0, y0, x1, y1 = values
    return {
        "x0": _round(x0),
        "y0": _round(y0),
        "x1": _round(x1),
        "y1": _round(y1),
        "width": _round(x1 - x0),
        "height": _round(y1 - y0),
    }


def _rgb(color: int) -> str:
    return f"#{color & 0xFFFFFF:06x}"


def _clean_span(span: dict[str, Any]) -> dict[str, Any]:
    return {
        "text": span.get("text", ""),
        "bbox": _rect(span["bbox"]),
        "origin": [_round(v) for v in span.get("origin", [])],
        "font": span.get("font"),
        "size": _round(span.get("size")),
        "flags": span.get("flags"),
        "char_flags": span.get("char_flags"),
        "color": _rgb(span.get("color", 0)),
        "alpha": span.get("alpha"),
        "ascender": _round(span.get("ascender")),
        "descender": _round(span.get("descender")),
    }


def _clean_text_block(block: dict[str, Any], index: int) -> dict[str, Any]:
    lines = []
    text_parts: list[str] = []
    for line in block.get("lines", []):
        spans = [_clean_span(span) for span in line.get("spans", [])]
        line_text = "".join(span["text"] for span in spans)
        text_parts.append(line_text)
        lines.append(
            {
                "bbox": _rect(line["bbox"]),
                "writing_mode": line.get("wmode"),
                "direction": [_round(v) for v in line.get("dir", [])],
                "text": line_text,
                "spans": spans,
            }
        )
    return {
        "id": f"text_{index:03d}",
        "type": "text",
        "block_number": block.get("number"),
        "bbox": _rect(block["bbox"]),
        "text": "\n".join(text_parts),
        "lines": lines,
    }


def _clean_image_block(block: dict[str, Any], index: int) -> dict[str, Any]:
    payload = block.get("image", b"")
    return {
        "id": f"image_{index:03d}",
        "type": "image",
        "block_number": block.get("number"),
        "bbox": _rect(block["bbox"]),
        "pixel_width": block.get("width"),
        "pixel_height": block.get("height"),
        "bits_per_component": block.get("bpc"),
        "colorspace": block.get("colorspace"),
        "x_resolution": block.get("xres"),
        "y_resolution": block.get("yres"),
        "transform": [_round(v) for v in block.get("transform", [])],
        "extension": block.get("ext"),
        "byte_size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest() if payload else None,
        "immutable": True,
    }


def _font_record(record: tuple[Any, ...]) -> dict[str, Any]:
    names = ["xref", "extension", "type", "base_font", "resource_name", "encoding", "referencer"]
    return {name: record[i] if i < len(record) else None for i, name in enumerate(names)}


def _drawing_record(drawing: dict[str, Any], index: int) -> dict[str, Any]:
    result = {
        "id": f"drawing_{index:03d}",
        "type": drawing.get("type"),
        "bbox": _rect(drawing["rect"]),
        "fill": drawing.get("fill"),
        "color": drawing.get("color"),
        "fill_opacity": _round(drawing.get("fill_opacity")),
        "stroke_opacity": _round(drawing.get("stroke_opacity")),
        "width": _round(drawing.get("width")),
        "close_path": drawing.get("closePath"),
        "layer": drawing.get("layer"),
        "sequence_number": drawing.get("seqno"),
        "item_count": len(drawing.get("items", [])),
    }
    return result




def inspect_page(page: fitz.Page) -> tuple[dict[str, Any], PageMetrics]:
    page_dict = page.get_text("dict", sort=False)
    text_blocks: list[dict[str, Any]] = []
    image_blocks: list[dict[str, Any]] = []
    spans: list[dict[str, Any]] = []
    for block in page_dict.get("blocks", []):
        if block.get("type") == 0:
            cleaned = _clean_text_block(block, len(text_blocks) + 1)
            text_blocks.append(cleaned)
            spans.extend(span for line in cleaned["lines"] for span in line["spans"])
        elif block.get("type") == 1:
            image_blocks.append(_clean_image_block(block, len(image_blocks) + 1))

    recover_pattern_text_colors(page, spans)

    drawings = [_drawing_record(item, i + 1) for i, item in enumerate(page.get_drawings())]
    fonts = [_font_record(record) for record in page.get_fonts(full=True)]
    annotations = []
    annot = page.first_annot
    while annot:
        annotations.append(
            {
                "type": annot.type,
                "bbox": _rect(annot.rect),
                "info": annot.info,
            }
        )
        annot = annot.next

    font_sizes = [float(span["size"]) for span in spans if span.get("text", "").strip()]
    body_size = Counter(round(size, 1) for size in font_sizes).most_common(1)
    body_size_value = body_size[0][0] if body_size else 0.0
    bottom_cutoff = page.rect.height * 0.72
    small_bottom = sum(
        len(span["text"].strip())
        for span in spans
        if span["bbox"]["y0"] >= bottom_cutoff and float(span["size"] or 0) <= max(8.0, body_size_value * 0.82)
    )
    x_positions = sorted(block["bbox"]["x0"] for block in text_blocks if block["text"].strip())
    x_bands: list[float] = []
    for x in x_positions:
        if not x_bands or abs(x - x_bands[-1]) > 18:
            x_bands.append(x)

    metrics = PageMetrics(
        page_number=page.number + 1,
        width=round(page.rect.width, 3),
        height=round(page.rect.height, 3),
        text_chars=sum(len(block["text"].strip()) for block in text_blocks),
        text_blocks=len(text_blocks),
        image_blocks=len(image_blocks),
        vector_drawings=len(drawings),
        fonts=len({span["font"] for span in spans if span.get("font")}),
        max_font_size=round(max(font_sizes, default=0.0), 3),
        min_font_size=round(min(font_sizes, default=0.0), 3),
        small_text_chars_near_bottom=small_bottom,
        x_bands=len(x_bands),
    )
    payload = {
        "schema_version": "0.1.0",
        "page_number": page.number + 1,
        "page_index": page.number,
        "page_box": _rect(page.rect),
        "rotation": page.rotation,
        "metrics": metrics.as_dict(),
        "text_blocks": text_blocks,
        "image_blocks": image_blocks,
        "fonts": fonts,
        "vector_drawings": drawings,
        "links": page.get_links(),
        "annotations": annotations,
    }
    return payload, metrics


def _best(metrics: list[PageMetrics], score, excluded: set[int]) -> int | None:
    available = [metric for metric in metrics if metric.page_number not in excluded]
    if not available:
        return None
    return max(available, key=score).page_number


def select_benchmarks(metrics: list[PageMetrics], count: int) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    used: set[int] = set()

    def add(page_number: int | None, archetype: str, rationale: str) -> None:
        if page_number is not None and page_number not in used and len(selected) < count:
            used.add(page_number)
            selected.append({"page_number": page_number, "archetype": archetype, "rationale": rationale})

    add(1, "cover", "First page; establishes full-bleed artwork and title treatment.")
    add(
        _best(metrics, lambda m: m.max_font_size * 5 - m.text_chars * 0.02, used),
        "chapter_opening",
        "Largest display typography with relatively sparse text.",
    )
    add(
        _best(metrics, lambda m: m.vector_drawings * 10 + m.image_blocks * 500 + m.text_chars * 0.05, used),
        "figure_or_image",
        "Strongest mix of native raster/vector artwork and surrounding text.",
    )
    add(
        _best(metrics, lambda m: m.small_text_chars_near_bottom * 10 + m.text_chars, used),
        "footnote_heavy",
        "Highest concentration of small text in the lower page region.",
    )
    add(
        _best(metrics, lambda m: m.text_blocks * 30 + m.x_bands * 80 + m.fonts * 20, used),
        "complex_multistream",
        "Most fragmented, multi-column native text structure.",
    )
    body_candidates = [
        m
        for m in metrics
        if m.page_number not in used
        and m.image_blocks == 0
        and m.vector_drawings <= 2
        and m.x_bands <= 2
        and m.small_text_chars_near_bottom == 0
        and m.text_chars >= 1_000
    ]
    median_chars = sorted((m.text_chars for m in body_candidates))[len(body_candidates) // 2] if body_candidates else 0
    add(
        max(body_candidates, key=lambda m: 500 - abs(m.text_chars - median_chars)).page_number if body_candidates else None,
        "body",
        "Representative text-led page without figures, sidebars, or bottom footnote pressure.",
    )
    for metric in sorted(metrics, key=lambda m: m.text_chars, reverse=True):
        add(metric.page_number, "dense_text", "Additional high-density page for coverage.")
    return selected


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def _render_page(page: fitz.Page, output: Path, dpi: int) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    pixmap = page.get_pixmap(dpi=dpi, alpha=False, annots=True)
    pixmap.save(output)


def _write_benchmark_package(output_root: Path, page_payload: dict[str, Any], page: fitz.Page, dpi: int) -> None:
    page_number = page.number + 1
    package = output_root / "benchmark_pages" / f"page_{page_number:04d}"
    _render_page(page, package / "original.png", dpi)
    _write_json(package / "page.json", page_payload)
    _write_json(package / "blocks.json", page_payload["text_blocks"])
    _write_json(package / "fonts.json", page_payload["fonts"])
    _write_json(package / "images.json", page_payload["image_blocks"])
    _write_json(package / "drawings.json", page_payload["vector_drawings"])


def _load_benchmark_config(path: Path, page_count: int) -> list[dict[str, Any]]:
    config = json.loads(path.read_text(encoding="utf-8"))
    benchmarks = config.get("benchmark_pages", [])
    if not benchmarks:
        raise ValueError(f"No benchmark_pages found in {path}")
    numbers = [item.get("page_number") for item in benchmarks]
    if any(not isinstance(number, int) or not 1 <= number <= page_count for number in numbers):
        raise ValueError(f"Benchmark page numbers must be between 1 and {page_count}")
    if len(numbers) != len(set(numbers)):
        raise ValueError("Benchmark page numbers must be unique")
    return benchmarks


def run(
    input_pdf: Path,
    output_root: Path,
    count: int,
    dpi: int,
    copy_source: bool,
    benchmark_config: Path | None = None,
) -> dict[str, Any]:
    input_pdf = input_pdf.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    source_copy = output_root / "source.pdf"
    if copy_source and input_pdf != source_copy.resolve():
        shutil.copy2(input_pdf, source_copy)

    from .font_encoding import repair_extraction_fonts
    document = fitz.open(input_pdf)
    corrected_fonts = repair_extraction_fonts(document)
    pages: list[dict[str, Any]] = []
    metrics: list[PageMetrics] = []
    for page in document:
        payload, page_metrics = inspect_page(page)
        pages.append(payload)
        metrics.append(page_metrics)
        _write_json(output_root / "native" / "pages" / f"page_{page.number + 1:04d}.json", payload)

    benchmarks = (
        _load_benchmark_config(benchmark_config, document.page_count)
        if benchmark_config
        else select_benchmarks(metrics, count)
    )
    for item in benchmarks:
        page_number = item["page_number"]
        _write_benchmark_package(output_root, pages[page_number - 1], document[page_number - 1], dpi)

    all_fonts: dict[tuple[Any, ...], dict[str, Any]] = {}
    for page in pages:
        for font in page["fonts"]:
            key = tuple(font.get(name) for name in ("xref", "base_font", "resource_name", "encoding"))
            all_fonts[key] = font

    manifest = {
        "schema_version": "0.1.0",
        "source": {
            "input_path": str(input_pdf),
            "workspace_copy": str(source_copy) if copy_source else None,
            "sha256": hashlib.sha256(input_pdf.read_bytes()).hexdigest(),
            "page_count": document.page_count,
            "metadata": document.metadata,
            "table_of_contents": document.get_toc(simple=False),
        },
        "inspection": {
            "engine": "PyMuPDF",
            "engine_version": fitz.version[0],
            "render_dpi": dpi,
            "alternate_glyph_font_xrefs": corrected_fonts,
            "scope": "All pages inspected; selected benchmark pages rendered.",
            "benchmark_selection": (
                {"method": "visually_confirmed_config", "config_path": str(benchmark_config.resolve())}
                if benchmark_config
                else {"method": "deterministic_heuristic"}
            ),
        },
        "benchmark_pages": benchmarks,
        "page_metrics": [metric.as_dict() for metric in metrics],
        "book_fonts": list(all_fonts.values()),
        "warnings": [
            "Semantic roles are not inferred in Phase 1.",
            "Image bytes are represented by hashes and geometry, not embedded in JSON.",
            "Vector drawings are summarized; their low-level path commands remain in the source PDF.",
        ],
    }
    _write_json(output_root / "native" / "manifest.json", manifest)
    document.close()
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect a designed PDF without translating or modifying it.")
    parser.add_argument("input_pdf", type=Path)
    parser.add_argument("--output-root", type=Path, default=Path("books/my_book"))
    parser.add_argument("--count", type=int, default=6)
    parser.add_argument("--dpi", type=int, default=220)
    parser.add_argument("--benchmark-config", type=Path)
    parser.add_argument("--no-copy-source", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not 1 <= args.count <= 12:
        raise SystemExit("--count must be between 1 and 12")
    if not 72 <= args.dpi <= 600:
        raise SystemExit("--dpi must be between 72 and 600")
    manifest = run(
        args.input_pdf,
        args.output_root,
        args.count,
        args.dpi,
        not args.no_copy_source,
        args.benchmark_config,
    )
    print(json.dumps({"page_count": manifest["source"]["page_count"], "benchmark_pages": manifest["benchmark_pages"]}, indent=2))


if __name__ == "__main__":
    main()
