import os
from unittest.mock import patch

import pymupdf

from pdftranslate.agent import workflow


def test_standard_and_routed_resume(tmp_path):
    source = tmp_path / "source.pdf"
    root = tmp_path / "task"
    with pymupdf.open() as pdf:
        for i in range(2):
            pdf.new_page().insert_text((50, 60), f"Page {i + 1}")
        pdf.save(source)
    decisions = [{"page": 1, "route": "standard", "reason": "ordinary text"},
                 {"page": 2, "route": "visual", "reason": "check title"}]
    config = {"PARADOC_ROUTER_URL": "http://localhost/example", "PARADOC_ROUTER_MODEL": "test"}
    with patch.dict(os.environ, config), patch("pdftranslate.routing.classify", return_value=decisions) as model:
        assert "routing" not in workflow(source, root)
        model.assert_not_called()
        result = workflow(source, root, routed=True)
        assert [p["page"] for p in result["visual_review"]] == [2]
        import json
        path = root / "translations.json"
        data = json.loads(path.read_text())
        for page in data["pages"].values():
            for block in page.values():
                block["translated_html"] = "示例"
        data["translation_status"] = "FROZEN"
        path.write_text(json.dumps(data))
        result = workflow(source, root, routed=True)
        from pathlib import Path
        assert Path(result["visual_review"][0]["translated_image"]).exists()
        model.assert_called_once()


def test_numeric_column_requires_paired_rows():
    from pdftranslate.routing import apply_alignment_evidence

    def line(text, x0, x1, y):
        return {"text": text, "bbox": {"x0": x0, "x1": x1, "y0": y, "y1": y + 10,
                                      "height": 10, "width": x1 - x0}}

    lines = [line(str(i), 240, 260, 20 * i) for i in range(1, 6)]
    scene = {"page_box": {"width": 300}, "text_blocks": [{"lines": lines}]}
    row = {"route": "standard", "reason": "single column"}
    assert apply_alignment_evidence(row, scene) == row
    lines.extend(line("label", 30, 150, 20 * i) for i in range(1, 6))
    result = apply_alignment_evidence(row, scene)
    assert result["route"] == "visual"
    assert result["model_reason"] == row["reason"]
