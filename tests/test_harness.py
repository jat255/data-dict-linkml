import run_examples


def test_local_imports_drops_linkml_builtins():
    schema = {"imports": ["linkml:types", "linkml:extensions", "./core", "types/units"]}
    assert run_examples.local_imports(schema) == ["./core", "types/units"]


def test_local_imports_handles_missing_key():
    assert run_examples.local_imports({}) == []


def test_raw_github_url_resolves_relative_import():
    src = "https://raw.githubusercontent.com/org/repo/abc123/src/schema/main.yaml"
    assert run_examples.raw_github_url(src, "./core") == (
        "https://raw.githubusercontent.com/org/repo/abc123/src/schema/core.yaml"
    )
    assert run_examples.raw_github_url(src, "../shared/types") == (
        "https://raw.githubusercontent.com/org/repo/abc123/src/shared/types.yaml"
    )
