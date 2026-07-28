import json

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


def _make_vendored_src(tmp_path, example_name):
    """Set up examples/<example_name>/src/ with an arbitrary aaa.yaml (would sort
    first alphabetically, i.e. what the old glob-based picker grabbed) and the
    real entrypoint main.yaml."""
    src_dir = tmp_path / example_name / "src"
    src_dir.mkdir(parents=True)
    (src_dir / "aaa.yaml").write_text("id: aaa-vendored-decoy\nname: aaa\n")
    (src_dir / "main.yaml").write_text("id: https://example.org/main\nname: main\n")
    return src_dir


def test_source_excerpt_uses_manifest_entrypoint_not_arbitrary_glob(tmp_path):
    _make_vendored_src(tmp_path, "myexample")
    manifest = {"myexample": "main.yaml"}
    excerpt = build_site_pages.source_excerpt_for(
        "myexample", examples_dir=tmp_path, manifest=manifest
    )
    assert "https://example.org/main" in excerpt
    assert "aaa-vendored-decoy" not in excerpt


def test_source_excerpt_falls_back_to_glob_without_manifest_entry(tmp_path):
    src_dir = tmp_path / "otherexample" / "src"
    src_dir.mkdir(parents=True)
    (src_dir / "only.yaml").write_text("id: only-file\n")
    excerpt = build_site_pages.source_excerpt_for(
        "otherexample", examples_dir=tmp_path, manifest={}
    )
    assert "only-file" in excerpt


def test_source_excerpt_falls_back_to_glob_when_entrypoint_file_missing(tmp_path):
    src_dir = tmp_path / "missingentry" / "src"
    src_dir.mkdir(parents=True)
    (src_dir / "fallback.yaml").write_text("id: fallback-file\n")
    manifest = {"missingentry": "does-not-exist.yaml"}
    excerpt = build_site_pages.source_excerpt_for(
        "missingentry", examples_dir=tmp_path, manifest=manifest
    )
    assert "fallback-file" in excerpt


def test_main_writes_page_using_manifest_entrypoint(tmp_path, monkeypatch):
    """End-to-end: main() must honor examples/manifest.yaml's entrypoint, not
    grab whatever *.yaml the glob happens to find first."""
    examples_dir = tmp_path / "examples"
    site_dir = tmp_path / "site"
    ex_dir = examples_dir / "myexample"
    src_dir = ex_dir / "src"
    src_dir.mkdir(parents=True)
    (src_dir / "aaa.yaml").write_text("id: aaa-vendored-decoy\nname: aaa\n")
    (src_dir / "main.yaml").write_text("id: https://example.org/main\nname: main\n")
    (ex_dir / "report.json").write_text(json.dumps({
        "name": "myexample", "domain": "Test", "source_url": "http://x", "ref": "abc",
        "validate_spec": {"ok": True}, "counts": {}, "constructs": {},
    }))
    (examples_dir / "manifest.yaml").write_text(
        "- name: myexample\n  entrypoint: main.yaml\n"
    )
    monkeypatch.setattr(build_site_pages, "EXAMPLES_DIR", examples_dir)
    monkeypatch.setattr(build_site_pages, "SITE_DIR", site_dir)

    build_site_pages.main()

    page = (site_dir / "examples" / "myexample.qmd").read_text()
    assert "https://example.org/main" in page
    assert "aaa-vendored-decoy" not in page


def test_fence_for_plain_content_uses_three_backticks():
    assert build_site_pages._fence_for("plain: yaml\ncontent") == "```"


def test_fence_for_content_with_backtick_run_uses_longer_fence():
    content = "some text with ``` inside it"
    fence = build_site_pages._fence_for(content)
    assert len(fence) >= 4
    assert fence not in content  # fence must not itself appear in the content


def test_example_page_wraps_backtick_containing_excerpt_in_longer_fence():
    report = {"name": "alpha", "domain": "D1", "validate_spec": {"ok": True}, "counts": {}}
    dd_text_with_fence = "some yaml\nwith a ``` run inside\n"
    page = build_site_pages.example_page(report, "plain source", dd_text_with_fence, "")
    assert "````" in page
    assert dd_text_with_fence.strip() in page
