import build_site_pages


def test_badge_maps_vocab_to_span():
    assert "clean" in build_site_pages.badge("clean")
    assert "{.dd-clean}" in build_site_pages.badge("clean")
    assert "{.dd-hole}" in build_site_pages.badge("hole")


def test_matrix_page_has_row_per_report_and_links():
    reports = [
        {"name": "alpha", "domain": "D1",
         "validate_spec": {"ok": True}, "generate": {"ok": True},
         "constructs": {"inheritance": "flattened", "enums": "clean", "units": "n/a",
                        "foreign_keys": "clean", "bounds": "hole", "examples": "clean",
                        "uris": "dropped", "nested_objects": "n/a"}},
        {"name": "beta", "domain": "D2",
         "validate_spec": {"ok": False}, "generate": {"ok": False},
         "constructs": {}},
    ]
    page = build_site_pages.matrix_page(reports)
    assert "examples/alpha.qmd" in page
    assert "examples/beta.qmd" in page
    assert "D1" in page and "D2" in page
    assert page.startswith("---")  # YAML front matter
