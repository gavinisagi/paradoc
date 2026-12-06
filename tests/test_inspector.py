from pdftranslate.inspector import PageMetrics, select_benchmarks


def test_select_benchmarks_returns_unique_pages() -> None:
    metrics = [
        PageMetrics(i, 400, 600, 100 * i, i, i % 2, i * 2, i % 3 + 1, 10 + i, 6, i * 3, i % 4 + 1)
        for i in range(1, 9)
    ]
    selected = select_benchmarks(metrics, 6)
    pages = [item["page_number"] for item in selected]
    assert len(pages) == 6
    assert len(set(pages)) == len(pages)
    assert pages[0] == 1


def test_vector_heavy_page_is_selected_as_figure() -> None:
    metrics = [
        PageMetrics(1, 400, 600, 50, 1, 0, 2, 1, 12, 8, 0, 1),
        PageMetrics(2, 400, 600, 20, 1, 0, 1, 1, 24, 24, 0, 1),
        PageMetrics(3, 400, 600, 900, 12, 0, 350, 3, 11, 6, 50, 3),
        PageMetrics(4, 400, 600, 1800, 8, 0, 0, 2, 10, 7, 500, 2),
        PageMetrics(5, 400, 600, 1600, 15, 0, 0, 5, 10, 6, 100, 5),
        PageMetrics(6, 400, 600, 1400, 4, 0, 0, 2, 10, 7, 0, 2),
    ]
    selected = select_benchmarks(metrics, 6)
    figure = next(item for item in selected if item["archetype"] == "figure_or_image")
    assert figure["page_number"] == 3
