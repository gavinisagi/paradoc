from pdftranslate.list_items import item_scene


def line(text, x, y):
    return {"text": text, "bbox": {"x0": x, "y0": y, "x1": 280, "y1": y + 10,
                                  "width": 280 - x, "height": 10}}


def test_cross_block_items_stop_at_prose():
    scene = {"text_blocks": [
        {"id": "a", "lines": [line("1. First", 40, 20)]},
        {"id": "b", "lines": [line("continued", 52, 32), line("2. Second", 40, 44),
                              line("New paragraph.", 20, 64)]}]}
    first, second, prose = item_scene(scene)["text_blocks"]
    assert (first["marker"], first["text"], first["source_blocks"]) == ("1.", "First\ncontinued", ["a", "b"])
    assert second["marker"] == "2."
    assert prose["text"] == "New paragraph."


def test_isolated_numeric_prefix_leaves_prose_unchanged():
    scene = {"text_blocks": [{"id": "a", "lines": [line("3. Example", 40, 20),
                                                  line("ordinary prose", 40, 32)]}]}
    assert item_scene(scene) is scene


def test_roman_sequences_and_overlapping_letter_labels():
    for markers in (["i.", "ii.", "iii.", "iv.", "v."], ["IX)", "X)", "XI)"],
                    ["(i)", "(ii)", "(iii)"], ["i", "ii", "iii"], ["h.", "i.", "j."]):
        scene = {"text_blocks": [{"id": "a", "lines": [
            line(marker + " Entry", 40, 20 + 12 * i) for i, marker in enumerate(markers)]}]}
        assert [b["marker"] for b in item_scene(scene)["text_blocks"]] == markers


def test_pronoun_and_isolated_roman_heading_leave_prose_unchanged():
    scene = {"text_blocks": [{"id": "a", "lines": [
        line("I saw it.", 40, 20), line("I remember.", 40, 32),
        line("III. Organization", 40, 60)]}]}
    assert item_scene(scene) is scene


def test_hanging_runs_do_not_require_known_labels():
    for prefix in ("§ ", "※ ", ""):
        scene = {"text_blocks": [
            {"id": "a", "lines": [line(prefix + "I remember", 40, 20)]},
            {"id": "b", "lines": [line("the bridge.", 55, 32),
                                  line(prefix + "We returned", 40, 52),
                                  line("in June.", 55, 64)]}]}
        first, second = item_scene(scene)["text_blocks"]
        assert first["list_item"] and second["list_item"]
        assert first.get("marker", "") == prefix.strip()
        assert first["text"] == "I remember\nthe bridge."
        assert first["source_blocks"] == ["a", "b"]


def test_repeated_first_line_indents_stay_prose():
    scene = {"text_blocks": [{"id": str(i), "lines": [
        line("Opening sentence", 55, i * 54), line("continues here", 40, i * 54 + 12),
        line("and ends here.", 40, i * 54 + 24)]} for i in range(3)]}
    assert item_scene(scene) is scene
