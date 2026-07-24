import yaml as _yaml
from pathlib import Path

import gen_data_dict
import run_examples
from linkml_runtime import SchemaView

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_classify_constructs_on_otters():
    gen_data_dict.LOSS.clear()
    out = gen_data_dict.generate(str(REPO_ROOT / "otters.linkml.yaml"))
    dd_doc = _yaml.safe_load(out)
    sv = SchemaView(str(REPO_ROOT / "otters.linkml.yaml"))
    c = run_examples.classify_constructs(sv, dd_doc, list(gen_data_dict.LOSS))
    assert c["inheritance"] == "flattened"   # NamedThing is abstract
    assert c["enums"] == "clean"             # SpeciesEnum has permissible_values
    assert c["units"] == "clean"             # kg / km2 carry units
    assert c["foreign_keys"] == "clean"      # Otter -> Territory relationship
    assert c["bounds"] == "clean"            # area maximum_value, etc.
    assert c["examples"] == "clean"          # slot_usage supplies examples
    assert c["uris"] == "dropped"            # schema has prefixes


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
