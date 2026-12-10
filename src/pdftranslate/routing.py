"""Optional page triage using an explicitly configured small chat model."""
import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

PROMPT = """Classify each source page for PDF translation layout review. Inputs are
layout measurements and bounding boxes only. Choose standard for regular prose,
including running footers, ordinary headings and short final lines. Choose visual
for tables, diagrams, covers, unusual title arrangements, likely scans, ambiguous
reading order or insufficient evidence. Sparse text alone does not prove a cover.
There is no quota. Return a JSON object with a pages array. For each supplied
page return page (integer), route (standard or visual), reason (specific evidence
in Chinese). Do not translate or propose layout changes."""


def alignment_evidence(scene):
    width = scene["page_box"]["width"]
    lines = [(line["text"].strip(), line["bbox"]) for block in scene["text_blocks"]
             for line in block["lines"] if line["text"].strip()]
    if not lines or width <= 0:
        return {}
    # Use the long prose lines to estimate the local column and its center.
    long = [box for _, box in lines if box["width"] > width * 0.5]
    left = sorted(b["x0"] for b in long)[len(long) // 2] if long else 0
    right = sorted(b["x1"] for b in long)[len(long) // 2] if long else width
    numeric = {}
    markers = {}
    hanging = 0
    short_runs = []
    previous = None
    run = 0
    for i, (text, box) in enumerate(lines):
        x, end = box["x0"], box["x1"]
        if text.isdecimal() and x > width / 2 and any(
            other["x1"] < x and abs(other["y1"] - box["y1"]) < box["height"] * 0.45
            for _, other in lines
        ):
            col = round(end / (width * 0.01))
            numeric[col] = numeric.get(col, 0) + 1
        if re.match(r"^(?:[0-9]+|[a-zA-Z]|[IVXLCDM]+)[.)]\s+", text):
            col = round(x / (width * 0.01))
            markers[col] = markers.get(col, 0) + 1
            if i + 1 < len(lines):
                following = lines[i + 1][1]
                if (width * 0.012 < following["x0"] - x < width * 0.1
                        and 0 < following["y0"] - box["y0"] < 2 * box["height"]):
                    hanging += 1
        anchor = None
        if long and box["width"] < width * 0.38 and x > left + width * 0.05:
            if abs((x + end) - (left + right)) < width * 0.06:
                anchor = "center"
            elif abs(end - right) < width * 0.04:
                anchor = "right"
        contiguous = i and 0 <= box["y0"] - lines[i - 1][1]["y0"] <= 2 * box["height"]
        if anchor and previous == anchor and contiguous:
            run += 1
        else:
            if run >= 2:
                short_runs.append([previous, run])
            run = int(bool(anchor))
        previous = anchor
    if run >= 2:
        short_runs.append([previous, run])
    return {"max_paired_numeric_rows_at_one_edge": max(numeric.values(), default=0),
            "marker_counts_by_x_percent": markers, "hanging_continuations": hanging,
            "short_aligned_runs_in_prose": short_runs}


def apply_alignment_evidence(row, scene):
    if row["route"] == "visual":
        return row
    evidence = alignment_evidence(scene)
    if not evidence:
        return row
    if evidence["max_paired_numeric_rows_at_one_edge"] >= 4:
        reason = "多行标签与同一边缘的数字列逐行配对"
    elif any(length >= 3 for _, length in evidence["short_aligned_runs_in_prose"]):
        reason = "正文栏内连续多行短文本共用独立对齐轴"
    elif (len(evidence["marker_counts_by_x_percent"]) >= 2
          and evidence["hanging_continuations"] >= 4
          and sum(evidence["marker_counts_by_x_percent"].values()) >= 5):
        reason = "多档编号起点同时伴有重复悬挂续行"
    else:
        return row
    return {**row, "route": "visual", "reason": reason, "model_reason": row["reason"]}


def profile(scene):
    def boxes(items):
        return [[round(item["bbox"][key], 1) for key in ("x0", "y0", "x1", "y1")]
                for item in items[:48]]
    return {"page": scene["page_number"], "metrics": scene["metrics"],
            "text_boxes": boxes(scene["text_blocks"]), "images": boxes(scene["image_blocks"]),
            "drawings": boxes(scene["vector_drawings"])}


def classify(endpoint, model, batch):
    body = {"model": model, "messages": [{"role": "system", "content": PROMPT},
            {"role": "user", "content": json.dumps(batch)}]}
    headers = {"Content-Type": "application/json"}
    if key := os.getenv("PARADOC_ROUTER_KEY"):
        headers["Authorization"] = "Bearer " + key
    request = Request(endpoint, data=json.dumps(body).encode(), headers=headers)
    with urlopen(request, timeout=60) as response:
        message = json.load(response)["choices"][0]["message"]["content"]
    return json.loads(message)["pages"]


def validate(rows, batch):
    expected = {page["page"] for page in batch}
    if not isinstance(rows, list) or len(rows) != len(expected):
        raise ValueError("Incomplete router result")
    for row in rows:
        if (not isinstance(row, dict) or type(row.get("page")) is not int
                or row["page"] not in expected or row.get("route") not in ("standard", "visual")
                or not isinstance(row.get("reason"), str) or not row["reason"].strip()):
            raise ValueError("Invalid router page, route or reason")
        expected.remove(row["page"])


def route_pages(root, manifest):
    endpoint = os.getenv("PARADOC_ROUTER_URL")
    model = os.getenv("PARADOC_ROUTER_MODEL")
    if not endpoint or not model:
        raise ValueError("Set PARADOC_ROUTER_URL and PARADOC_ROUTER_MODEL for routed workflow")
    directory = root / "routing"
    directory.mkdir(exist_ok=True)
    results = []
    for start in range(1, manifest["source"]["page_count"] + 1, 8):
        scenes = {n: json.loads((root / "native/pages" / f"page_{n:04d}.json").read_text())
                  for n in range(start, min(start + 8, manifest["source"]["page_count"] + 1))}
        batch = [profile(scene) for scene in scenes.values()]
        fingerprint = [manifest["source"]["sha256"], endpoint, model, PROMPT, batch]
        digest = hashlib.sha256(json.dumps(fingerprint).encode()).hexdigest()
        cache = directory / (digest + ".json")
        if cache.exists():
            rows = json.loads(cache.read_text())
            validate(rows, batch)
        else:
            rows = classify(endpoint, model, batch)
            validate(rows, batch)
            with NamedTemporaryFile(mode="w", dir=directory, delete=False) as temporary:
                json.dump(rows, temporary)
            Path(temporary.name).replace(cache)
        results.extend(apply_alignment_evidence(row, scenes[row["page"]])
                       for row in sorted(rows, key=lambda row: row["page"]))
    return results
