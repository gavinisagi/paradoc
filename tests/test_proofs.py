from pdftranslate.proofs import assess_pages


def test_strict_rate_and_stale_verdict():
    pages = [{"page": i, "sha256": str(i)} for i in range(1, 21)]
    rows = [dict(p, status="pass", evidence="Compared rendered page") for p in pages]
    rows[0]["status"] = "fail"
    assert assess_pages(pages, rows)["error_rate"] == 0.05
    assert not assess_pages(pages, rows)["below_five_percent"]
    rows[0]["status"] = "pass"
    assert assess_pages(pages, rows)["below_five_percent"]
    rows[0]["sha256"] = "previous image"
    result = assess_pages(pages, rows)
    assert result["pending"] == [1] and result["error_rate"] is None
