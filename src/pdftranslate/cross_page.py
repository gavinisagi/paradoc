from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _normalize_source(text: str) -> str:
    text = text.replace("\u00ad", "")
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"}))
    text = re.sub(r"-\s*\n\s*", "", text)
    return " ".join(text.split())


def _normalize_target(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _source_anchor_matches(anchor: str, block_text: str, side: str) -> bool:
    anchor_normalized = _normalize_source(anchor)
    block_normalized = _normalize_source(block_text)
    if anchor_normalized in block_normalized:
        return True
    words = anchor_normalized.split()
    if len(words) < 4:
        return False
    candidates = (
        (" ".join(words[index:]) for index in range(1, len(words) - 3))
        if side == "left"
        else (" ".join(words[:index]) for index in range(len(words) - 1, 3, -1))
    )
    return any(candidate in block_normalized for candidate in candidates)


def validate_cross_page_flows(
    flows_path: Path,
    scenes_root: Path,
    translations: dict[str, Any],
) -> list[dict[str, Any]]:
    data = _load(flows_path)
    validated: list[dict[str, Any]] = []
    for flow in data["flows"]:
        source = flow["source"]
        target = flow["target"]
        for side in ("left", "right"):
            anchor = source[side]
            scene = _load(scenes_root / f"page_{anchor['page']:04d}.json")
            block = next(item for item in scene["text_blocks"] if item["id"] == anchor["block_id"])
            if not _source_anchor_matches(anchor["boundary_text"], block["text"], side):
                raise ValueError(f"Source boundary text not found for flow {flow['id']} side={side}")

        joined = _normalize_target(target["left_segment"] + target["right_segment"])
        if joined != _normalize_target(target["combined"]):
            raise ValueError(f"Target segments do not reconstruct combined translation for {flow['id']}")
        if "…" in target["left_segment"] or "..." in target["left_segment"]:
            raise ValueError(f"Inserted ellipsis at page boundary for {flow['id']}")

        bindings = target.get("render_bindings") or [target["render_binding"]]
        for binding in bindings:
            rendered = translations["pages"][str(binding["page"])][binding["block_id"]]["translated_html"]
            rendered_normalized = _normalize_target(rendered)
            expected_normalized = _normalize_target(target[binding["segment"]])
            match_mode = binding.get("match", "exact")
            matches = {
                "exact": rendered_normalized == expected_normalized,
                "prefix": rendered_normalized.startswith(expected_normalized)
                or expected_normalized.startswith(rendered_normalized),
                "suffix": rendered_normalized.endswith(expected_normalized)
                or expected_normalized.endswith(rendered_normalized),
            }.get(match_mode)
            if matches is None:
                raise ValueError(f"Unknown render binding match mode: {match_mode}")
            if not matches:
                raise ValueError(
                    f"Rendered translation does not match aligned segment for {flow['id']} "
                    f"page={binding['page']} block={binding['block_id']}"
                )
        validated.append(
            {
                "id": flow["id"],
                "source_boundary": source["boundary"],
                "target_boundary": target["boundary"],
                "status": "ALIGNED_AND_FROZEN",
            }
        )
    return validated
