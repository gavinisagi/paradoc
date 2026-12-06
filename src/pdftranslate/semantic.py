"""Semantic reconstruction for reader-quality PDF translation.

PDF visual lines are not paragraphs.  This module retains source block and
span boundaries first, then merges only clear continuation lines.  It is the
input contract for the new reader renderer.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import re
from typing import Any


@dataclass
class SemanticUnit:
    source_block_ids: list[str]
    role: str
    source_kind: str
    source_style: dict[str, Any]
    translated_html: str
    bbox: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def validate_reader_contract(units: list[SemanticUnit], image_blocks: list[dict[str, Any]]) -> list[str]:
    """Return reader-blocking errors; an empty list is required to render."""
    errors: list[str] = []
    normalized: dict[str, list[str]] = {}
    for unit in units:
        text = re.sub(r"<[^>]+>", "", unit.translated_html)
        text = re.sub(r"\s+", "", text)
        if text:
            normalized.setdefault(text, []).append(",".join(unit.source_block_ids))
        if unit.role in {"chapter_title", "section_title"} and unit.source_kind == "line_run":
            errors.append(f"title {unit.source_block_ids} was not preserved as a distinct semantic block")
        if "speaker" in unit.translated_html and "<div class='speaker'>" not in unit.translated_html:
            errors.append(f"speaker markup missing for {unit.source_block_ids}")
    for text, sources in normalized.items():
        if len(sources) > 1 and len(text) > 20:
            errors.append(f"duplicate translated paragraph across {sources}")
    if image_blocks and not any(unit.role in {"caption", "caption_dark"} for unit in units):
        errors.append("figure page has image assets but no preserved caption object")
    return errors


def _box(block: dict[str, Any]) -> dict[str, float]:
    return {key: float(block["bbox"][key]) for key in ("x0", "y0", "x1", "y1")}


def _style(block: dict[str, Any]) -> dict[str, Any]:
    spans = [span for line in block.get("lines", []) for span in line.get("spans", [])]
    first = spans[0] if spans else {}
    return {
        "font": first.get("font"),
        "font_size": first.get("size"),
        "bold": bool(first.get("flags", 0) & 16),
        "italic": bool(first.get("flags", 0) & 2),
        "line_count": len(block.get("lines", [])),
    }


def _can_merge(previous: dict[str, Any], current: dict[str, Any]) -> bool:
    """Merge only adjacent one-line source blocks that are true continuations."""
    prior = _style(previous)
    next_style = _style(current)
    if prior["font"] != next_style["font"] or prior["font_size"] != next_style["font_size"]:
        return False
    gap = current["bbox"]["y0"] - previous["bbox"]["y1"]
    if not (-1.0 <= gap <= 5.0):
        return False
    # A first-line indent starts a fresh paragraph even when PDF line leading
    # leaves no visible blank.  This fixes the Demis Hassabis case.
    if current["bbox"]["x0"] - previous["bbox"]["x0"] >= 15:
        return False
    if len(previous.get("lines", [])) == 1 and len(current.get("lines", [])) == 1:
        return True
    # A source PDF can split a paragraph between extraction blocks.  Join
    # only an unfinished sentence that stays on the same text baseline.
    prior_text = previous.get("text", "").strip()
    return bool(prior_text) and not bool(re.search(r"[.!?。！？:：]$", prior_text))


def reconstruct_page(scene: dict[str, Any], translations: dict[str, Any]) -> list[SemanticUnit]:
    blocks = [block for block in scene["text_blocks"] if block["id"] in translations]
    blocks.sort(key=lambda block: (block["bbox"]["y0"], block["bbox"]["x0"]))
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for block in blocks:
        if current and _can_merge(current[-1], block):
            current.append(block)
        else:
            if current:
                groups.append(current)
            current = [block]
    if current:
        groups.append(current)

    units: list[SemanticUnit] = []
    for group in groups:
        roles = {translations[block["id"]]["role"] for block in group}
        if len(roles) != 1:
            # Style changes are semantic boundaries, never a reason to merge.
            for block in group:
                units.extend(reconstruct_page({"text_blocks": [block]}, translations))
            continue
        html_parts: list[str] = []
        for block in group:
            value = translations[block["id"]]["translated_html"].strip()
            if not html_parts or value != html_parts[-1]:
                html_parts.append(value)
        units.append(
            SemanticUnit(
                source_block_ids=[block["id"] for block in group],
                role=roles.pop(),
                source_kind="paragraph" if len(group[0].get("lines", [])) > 1 else "line_run",
                source_style=_style(group[0]),
                translated_html="".join(html_parts),
                bbox={
                    "x0": min(block["bbox"]["x0"] for block in group),
                    "y0": min(block["bbox"]["y0"] for block in group),
                    "x1": max(block["bbox"]["x1"] for block in group),
                    "y1": max(block["bbox"]["y1"] for block in group),
                },
            )
        )
    return units
