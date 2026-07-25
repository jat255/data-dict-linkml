import os
import tempfile
import textwrap

import gen_data_dict
from tests.conftest import REPO_ROOT, run_validate_spec


def _generate_from_text(schema_yaml: str) -> str:
    """Write a LinkML schema string to a temp file and run the generator on it."""
    gen_data_dict.LOSS.clear()
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
        fh.write(textwrap.dedent(schema_yaml))
        path = fh.name
    try:
        return gen_data_dict.generate(path)
    finally:
        os.unlink(path)


def test_otters_generates_valid_spec(data_dict_bin):
    gen_data_dict.LOSS.clear()
    out = gen_data_dict.generate(str(REPO_ROOT / "otters.linkml.yaml"))
    assert "name: Otter" in out
    assert "name: Territory" in out
    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


def test_otters_still_emits_its_one_many_to_one_relationship(data_dict_bin):
    """The valid single-valued identified FK (Otter.territory -> Territory.id)
    MUST survive the fix: exactly one relationship, a many-to-one join."""
    import yaml as _yaml

    gen_data_dict.LOSS.clear()
    out = gen_data_dict.generate(str(REPO_ROOT / "otters.linkml.yaml"))
    doc = _yaml.safe_load(out)
    rels = doc.get("relationships", [])
    assert len(rels) == 1, f"expected exactly one relationship, got {rels}"
    rel = rels[0]
    assert rel["join"] == "Otter.territory = Territory.id", rel
    assert rel["cardinality"] == "many-to-one", rel
    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


NO_IDENTIFIER_SCHEMA = """
    id: https://example.org/noid
    name: noid_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Child:
        description: A referenced class with NO identifier slot.
        attributes:
          label:
            range: string
            examples:
              - value: alpha
              - value: beta
      Parent:
        description: A parent whose single-valued slot ranges over Child.
        attributes:
          id:
            identifier: true
            range: integer
            examples:
              - value: "1"
              - value: "2"
          child:
            range: Child
            examples:
              - value: alpha
              - value: beta
"""


def test_fk_to_class_without_identifier_is_plain_string(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(NO_IDENTIFIER_SCHEMA)
    doc = _yaml.safe_load(out)

    # The generated spec must validate.
    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output

    # No relationships at all (the only class-valued slot was dropped).
    assert "child" not in _yaml.dump(doc.get("relationships", []))
    assert doc.get("relationships", []) == []

    # Parent.child is a plain string column with no foreign_key constraint.
    parent = next(t for t in doc["tables"] if t["name"] == "Parent")
    child_col = next(c for c in parent["columns"] if c["name"] == "child")
    assert child_col["type"] == "string", child_col
    assert "foreign_key" not in child_col.get("constraints", []), child_col

    # A loss note explaining the drop was recorded.
    assert any(
        "child" in m and "no identifier" in m for m in gen_data_dict.LOSS
    ), gen_data_dict.LOSS

    # No redundant generic "no data-dict type" note from a fallback map_type call.
    assert not any(
        "has no data-dict type" in m for m in gen_data_dict.LOSS
    ), gen_data_dict.LOSS


NUMERIC_JUNK_EXAMPLES_SCHEMA = """
    id: https://example.org/numjunk
    name: numjunk_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Observation:
        description: A class with a numeric slot polluted with non-numeric examples.
        attributes:
          id:
            identifier: true
            range: integer
            examples:
              - value: "1"
              - value: "2"
          alcohol_days_per_week:
            range: integer
            examples:
              - value: ""
              - value: alcohol_days_per_week
              - value: "5"
"""


def test_non_numeric_examples_dropped_from_numeric_column(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(NUMERIC_JUNK_EXAMPLES_SCHEMA)
    doc = _yaml.safe_load(out)

    obs = next(t for t in doc["tables"] if t["name"] == "Observation")
    col = next(c for c in obs["columns"] if c["name"] == "alcohol_days_per_week")
    assert col["examples"] == [5], col

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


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


def test_multivalued_fk_is_dropped_not_one_to_many(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(MULTIVALUED_SCHEMA)
    doc = _yaml.safe_load(out)

    # Passes validate-spec (no invalid one-to-many join emitted).
    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output

    # No relationships entry for the multivalued slot.
    assert doc.get("relationships", []) == [], doc.get("relationships")

    # Database.schemas has no foreign_key constraint and is a plain string.
    db = next(t for t in doc["tables"] if t["name"] == "Database")
    schemas_col = next(c for c in db["columns"] if c["name"] == "schemas")
    assert schemas_col["type"] == "string", schemas_col
    assert "foreign_key" not in schemas_col.get("constraints", []), schemas_col

    # A loss note explaining the multivalued drop was recorded.
    assert any(
        "schemas" in m and "multivalued" in m for m in gen_data_dict.LOSS
    ), gen_data_dict.LOSS

    # No redundant generic "no data-dict type" note from a fallback map_type call.
    assert not any(
        "has no data-dict type" in m for m in gen_data_dict.LOSS
    ), gen_data_dict.LOSS


NEWLINE_NAME_SCHEMA = """
    id: https://example.org/newline
    name: newline_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Child:
        description: A referenced class with a proper identifier.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: c1
              - value: c2
      Parent:
        description: A parent whose single-valued FK slot name has an embedded newline.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: p1
              - value: p2
          "weird\\nname":
            range: Child
"""


def test_embedded_newline_in_slot_name_is_sanitized(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(NEWLINE_NAME_SCHEMA)

    # No raw whitespace (newline OR space -- see _clean_name's docstring: a
    # bare join/assert identifier can't parse a multi-word name even without
    # a newline) survives anywhere in the emitted names.
    doc = _yaml.safe_load(out)

    parent = next(t for t in doc["tables"] if t["name"] == "Parent")
    col_names = [c["name"] for c in parent["columns"]]
    assert "weird_name" in col_names, col_names
    assert not any("\n" in n or " " in n for n in col_names), col_names

    rels = doc.get("relationships", [])
    assert len(rels) == 1, rels
    join = rels[0]["join"]
    assert "\n" not in join, join
    assert join == "Parent.weird_name = Child.id", join

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


INVALID_VERSION_SCHEMA = """
    id: https://example.org/badversion
    name: badversion_test
    version: v1.1-77-gfb63fbee
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Thing:
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: t1
              - value: t2
"""

VALID_VERSION_SCHEMA = """
    id: https://example.org/goodversion
    name: goodversion_test
    version: "1.2.3"
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Thing:
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: t1
              - value: t2
"""


def test_invalid_git_describe_version_is_omitted_with_loss_note(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(INVALID_VERSION_SCHEMA)
    doc = _yaml.safe_load(out)

    assert "version" not in doc, doc.get("version")
    assert any(
        "v1.1-77-gfb63fbee" in m and "version" in m for m in gen_data_dict.LOSS
    ), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


def test_valid_dotted_numeric_version_is_emitted(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(VALID_VERSION_SCHEMA)
    doc = _yaml.safe_load(out)

    assert doc["version"]["number"] == "1.2.3", doc.get("version")

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


TRAILING_NEWLINE_VERSION_SCHEMA = """
    id: https://example.org/trailingnewlineversion
    name: trailingnewlineversion_test
    version: "1.2.3\\n"
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Thing:
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: t1
              - value: t2
"""


def test_version_with_trailing_newline_is_rejected(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(TRAILING_NEWLINE_VERSION_SCHEMA)
    doc = _yaml.safe_load(out)

    # Python's `$` (non-MULTILINE) matches before a trailing '\n', so a naive
    # regex would let "1.2.3\n" slip through the generator's own gate even
    # though data-dict itself rejects it. The gate must be airtight on its own.
    assert "version" not in doc, doc.get("version")
    assert any(
        "not a valid data-dict" in m and "version" in m for m in gen_data_dict.LOSS
    ), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


SPACED_SLOT_NAME_SCHEMA = """
    id: https://example.org/spacedname
    name: spacedname_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Thing:
        description: A class with two columns sharing a spaced-name pattern.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: t1
              - value: t2
          "creation date":
            range: string
            examples:
              - value: "2024-01-01"
      OtherThing:
        description: Another class, reusing the same spaced-name pattern.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: o1
              - value: o2
          "creation date":
            range: string
            examples:
              - value: "2024-01-01"
"""


def test_spaced_name_is_cleaned_and_logged_as_loss_once(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(SPACED_SLOT_NAME_SCHEMA)
    doc = _yaml.safe_load(out)

    for cls_name in ("Thing", "OtherThing"):
        table = next(t for t in doc["tables"] if t["name"] == cls_name)
        col_names = [c["name"] for c in table["columns"]]
        assert "creation_date" in col_names, col_names

    normalization_notes = [m for m in gen_data_dict.LOSS if "normalized to" in m]
    assert any(
        "creation date" in m and "creation_date" in m for m in normalization_notes
    ), gen_data_dict.LOSS
    # Same (original -> cleaned) pair logged on two columns in two tables:
    # must be deduplicated to exactly one note.
    assert len(normalization_notes) == 1, normalization_notes

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output
