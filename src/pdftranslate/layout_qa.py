"""Low-cost layout QA for source/translation PDF pairs.

The default gate is deterministic.  Vision review is an escalation path for
the small set of pages whose geometry or semantic structure is anomalous.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pymupdf


MIN_COMPARABLE_FILL_RATIO = 0.80
MAX_COMPARABLE_FILL_RATIO = 1.20


@dataclass
class PageLayoutMetrics:
    page_number: int
    source_text_top: float | None
    source_text_bottom: float | None
    target_text_top: float | None
    target_text_bottom: float | None
    source_page_fill_ratio: float | None
    target_page_fill_ratio: float | None
    vertical_fill_ratio: float | None
    recommended_typographic_scale: float | None
    source_max_font_size: float | None
    target_max_font_size: float | None
    source_text_blocks: int
    target_text_blocks: int
    source_images: int
    target_images: int
    issues: list[str]
    vision_review: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _text_geometry(page: pymupdf.Page) -> tuple[float | None, float | None, int, float | None]:
    blocks = [block for block in page.get_text("blocks") if block[4].strip()]
    raw = page.get_text("dict")
    sizes = [
        float(span["size"])
        for block in raw.get("blocks", []) if block.get("type") == 0
        for line in block.get("lines", []) for span in line.get("spans", [])
        if span.get("text", "").strip()
    ]
    if not blocks:
        return None, None, 0, max(sizes) if sizes else None
    return min(float(b[1]) for b in blocks), max(float(b[3]) for b in blocks), len(blocks), max(sizes) if sizes else None


def compare_page(source: pymupdf.Page, target: pymupdf.Page, page_number: int) -> PageLayoutMetrics:
    source_top, source_bottom, source_blocks, source_max = _text_geometry(source)
    target_top, target_bottom, target_blocks, target_max = _text_geometry(target)
    ratio: float | None = None
    source_page_fill: float | None = None
    target_page_fill: float | None = None
    if None not in (source_top, source_bottom, target_top, target_bottom) and source_bottom > source_top:
        source_page_fill = (source_bottom - source_top) / source.rect.height
        target_page_fill = (target_bottom - target_top) / target.rect.height
        ratio = target_page_fill / source_page_fill

    source_images = len(source.get_images(full=True))
    target_images = len(target.get_images(full=True))
    issues: list[str] = []
    comparable_body_page = bool(
        ratio is not None
        and source_top is not None
        and source_bottom is not None
        and source_bottom - source_top > 300
    )
    recommended_scale: float | None = None
    if comparable_body_page and ratio < MIN_COMPARABLE_FILL_RATIO:
        issues.append("underfilled_translation")
        # Font growth increases both glyph height and wrapping.  Square-root
        # scaling is a stable first estimate before the renderer remeasures.
        recommended_scale = min(1.30, (MIN_COMPARABLE_FILL_RATIO / max(ratio, 0.01)) ** 0.5)
    if comparable_body_page and ratio > MAX_COMPARABLE_FILL_RATIO:
        issues.append("possible_overflow")
    target_has_artwork = bool(target_images or target.get_drawings())
    if source_images and not target_has_artwork:
        issues.append("missing_raster_image")
    if target_bottom is not None and target_bottom > target.rect.height - 45:
        issues.append("bottom_margin_too_small")
    if "�" in target.get_text():
        issues.append("replacement_character")

    # Visual escalation is reserved for layout classes that geometry cannot
    # validate: figure pages, cover-like pages, and strong hierarchy changes.
    source_text_span = (source_bottom - source_top) if source_top is not None and source_bottom is not None else 0
    vision_review = bool(
        source_images
        or source_text_span == 0
        or (source_max and target_max and source_max >= 1.65 * max(target_max, 0.1))
        or "missing_raster_image" in issues
    )
    return PageLayoutMetrics(
        page_number, source_top, source_bottom, target_top, target_bottom,
        source_page_fill, target_page_fill, ratio, recommended_scale,
        source_max, target_max, source_blocks, target_blocks,
        source_images, target_images, issues, vision_review,
    )


def audit_pair(source_path: Path, target_path: Path, start: int = 1, end: int | None = None) -> list[PageLayoutMetrics]:
    source = pymupdf.open(source_path)
    target = pymupdf.open(target_path)
    if end is None:
        end = min(len(source), len(target))
    if end > len(source) or end > len(target):
        raise ValueError("audit range exceeds one of the PDFs")
    try:
        return [compare_page(source[index], target[index], index + 1) for index in range(start - 1, end)]
    finally:
        source.close(); target.close()
