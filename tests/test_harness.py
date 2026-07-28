import textwrap

import yaml as _yaml
from pathlib import Path

import gen_data_dict
import run_examples
from linkml_runtime import SchemaView

from tests.conftest import REPO_ROOT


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
    assert c["nested_objects"] == "n/a"      # the one class ref formed a valid FK; nothing dropped


# A multivalued class-valued slot whose target DOES have an identifier: still
# can't form a valid data-dict FK (parent-side multivalued -> S06), so the
# generator drops the reference to a plain string column and logs a
# "relationship lost" loss note. classify_constructs should call this
# "dropped", not the old "fk-coerced" (nothing is coerced into an FK column).
MULTIVALUED_SCHEMA = """
    id: https://example.org/mv
    name: mv_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Schema:
        description: A schema with a proper identifier.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: s1
              - value: s2
      Database:
        description: A database containing many schemas (multivalued FK).
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: d1
              - value: d2
          schemas:
            range: Schema
            multivalued: true
            examples:
              - value: s1
              - value: s2
"""


def test_classify_constructs_labels_dropped_class_reference(tmp_path):
    gen_data_dict.LOSS.clear()
    schema_path = tmp_path / "mv.yaml"
    schema_path.write_text(textwrap.dedent(MULTIVALUED_SCHEMA))
    out = gen_data_dict.generate(str(schema_path))
    dd_doc = _yaml.safe_load(out)
    sv = SchemaView(str(schema_path))
    c = run_examples.classify_constructs(sv, dd_doc, list(gen_data_dict.LOSS))
    # No valid relationship was emitted, but the schema DOES have a
    # class-valued slot (Database.schemas) -- so this must read "dropped",
    # not the misleading "n/a" (which would imply no class references exist).
    assert c["foreign_keys"] == "dropped"
    assert c["nested_objects"] == "dropped"


FILLED_SCHEMA = """
    id: https://example.org/filled
    name: filled_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Thing:
        description: A schema exercising both an unbounded range and a placeholder example.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: t1
              - value: t2
          when:
            range: date
          note:
            range: string
"""


def test_classify_constructs_marks_filled(tmp_path):
    gen_data_dict.LOSS.clear()
    schema_path = tmp_path / "filled.yaml"
    schema_path.write_text(textwrap.dedent(FILLED_SCHEMA))
    out = gen_data_dict.generate(str(schema_path))
    dd_doc = _yaml.safe_load(out)
    sv = SchemaView(str(schema_path))
    c = run_examples.classify_constructs(sv, dd_doc, list(gen_data_dict.LOSS))
    # The date column got an unbounded range fill; the string column got a
    # placeholder example fill -- both must read "filled", not "clean".
    assert c["bounds"] == "filled", c
    assert c["examples"] == "filled", c


def test_classify_constructs_otters_not_filled():
    # otters is fully annotated: its bounds/examples are real, so it must NOT
    # be reported as "filled".
    gen_data_dict.LOSS.clear()
    out = gen_data_dict.generate(str(REPO_ROOT / "otters.linkml.yaml"))
    dd_doc = _yaml.safe_load(out)
    sv = SchemaView(str(REPO_ROOT / "otters.linkml.yaml"))
    c = run_examples.classify_constructs(sv, dd_doc, list(gen_data_dict.LOSS))
    assert c["bounds"] == "clean", c
    assert c["examples"] == "clean", c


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


def test_build_report_on_unloadable_schema(tmp_path):
    bad = tmp_path / "src" / "bad.yaml"
    bad.parent.mkdir(parents=True)
    bad.write_text("this: is: not: valid: linkml\n\t- broken")
    entry = {"name": "bad", "domain": "x", "source_url": "", "ref": ""}
    report = run_examples.build_report(entry, bad, "/nonexistent/data-dict")
    assert report["load"]["ok"] is False
    assert report["load"]["error"]
    assert set(report["constructs"]) == set(run_examples.CONSTRUCT_KEYS)
    assert set(report["counts"]) == set(run_examples.COUNT_KEYS)


def test_build_report_catches_post_generate_exception(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("classify blew up")
    monkeypatch.setattr(run_examples, "classify_constructs", boom)
    # otters lives at repo root; build_report writes data-dict.yaml next to src/
    src = REPO_ROOT / "otters.linkml.yaml"
    # copy otters into a tmp src/ dir so generated files land in tmp, not the repo
    work = tmp_path / "otters" / "src"
    work.mkdir(parents=True)
    (work / "otters.linkml.yaml").write_text(src.read_text())
    entry = {"name": "otters", "domain": "x", "source_url": "", "ref": ""}
    report = run_examples.build_report(entry, work / "otters.linkml.yaml", "/nonexistent/data-dict")
    assert report["generate"]["ok"] is True          # got past generate
    assert report["validate_spec"]["ok"] is False     # post-generate failure recorded
    assert report["validate_spec"]["output"]          # error text captured
    assert set(report["constructs"]) == set(run_examples.CONSTRUCT_KEYS)


def test_cmd_offline_continues_after_build_report_raises(tmp_path, monkeypatch):
    ex = tmp_path / "examples"
    for name in ("one", "two"):
        (ex / name / "src").mkdir(parents=True)
        (ex / name / "src" / "s.yaml").write_text("name: x\n")
    (ex / "manifest.yaml").write_text(
        "- {name: one, domain: d, entrypoint: s.yaml}\n"
        "- {name: two, domain: d, entrypoint: s.yaml}\n"
    )
    monkeypatch.setattr(run_examples, "EXAMPLES_DIR", ex)
    def boom(*a, **k):
        raise RuntimeError("build blew up")
    monkeypatch.setattr(run_examples, "build_report", boom)
    run_examples.cmd_offline()
    assert (ex / "one" / "report.json").exists()
    assert (ex / "two" / "report.json").exists()   # loop did NOT abort on the first
