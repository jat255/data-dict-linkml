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


# ---------------------------------------------------------------------------
# Honest fills: under-annotated schemas convert without going typeless and
# without fabricating real-looking data.
# ---------------------------------------------------------------------------

FK_STRING_ID_SCHEMA = """
    id: https://example.org/fkstr
    name: fkstr_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Gene:
        description: A referenced class whose identifier is a string CURIE.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: "HGNC:1"
              - value: "HGNC:2"
      Association:
        description: A class with a single-valued FK to Gene (a string id).
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: a1
              - value: a2
          subject:
            range: Gene
"""


def test_fk_to_string_identifier_is_string_column(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(FK_STRING_ID_SCHEMA)
    doc = _yaml.safe_load(out)

    assoc = next(t for t in doc["tables"] if t["name"] == "Association")
    subject = next(c for c in assoc["columns"] if c["name"] == "subject")
    # Change 1: FK column takes the referenced identifier's type (string here),
    # NOT the old blanket number(id).
    assert subject["type"] == "string", subject
    assert "foreign_key" in subject.get("constraints", []), subject
    # A valid relationship still joins the string FK to the string id.
    rels = doc.get("relationships", [])
    assert any(r["join"] == "Association.subject = Gene.id" for r in rels), rels

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


FK_INT_ID_SCHEMA = """
    id: https://example.org/fkint
    name: fkint_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Territory:
        description: A referenced class whose identifier is an integer.
        attributes:
          id:
            identifier: true
            range: integer
            examples:
              - value: "1"
              - value: "2"
      Otter:
        description: A class with a single-valued FK to Territory (an integer id).
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: o1
              - value: o2
          territory:
            range: Territory
            examples:
              - value: "1"
              - value: "2"
"""


def test_fk_to_integer_identifier_is_number_id(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(FK_INT_ID_SCHEMA)
    doc = _yaml.safe_load(out)

    otter = next(t for t in doc["tables"] if t["name"] == "Otter")
    territory = next(c for c in otter["columns"] if c["name"] == "territory")
    # FK to an integer identifier stays number(id).
    assert territory["type"] == "number(id)", territory

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


FK_INT_ID_NO_EXAMPLES_SCHEMA = """
    id: https://example.org/fkintnoex
    name: fkintnoex_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Territory:
        description: A referenced class whose identifier is an integer.
        attributes:
          id:
            identifier: true
            range: integer
            examples:
              - value: "1"
              - value: "2"
      Otter:
        description: A class with a single-valued FK to Territory, but the FK
          slot itself declares NO examples.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: o1
              - value: o2
          territory:
            range: Territory
"""


def test_fk_to_integer_identifier_with_no_examples_is_typeless(data_dict_bin):
    """Regression for the example-hole bug: a FK column whose target
    identifier is number(id), with no examples of its own, must NOT be
    re-typed to number(quantity) (that would disagree in type with
    Territory.id and silently break the FK/PK type-matching guarantee).
    It must instead be emitted typeless (no `type` key at all)."""
    import yaml as _yaml

    out = _generate_from_text(FK_INT_ID_NO_EXAMPLES_SCHEMA)
    doc = _yaml.safe_load(out)

    otter = next(t for t in doc["tables"] if t["name"] == "Otter")
    territory = next(c for c in otter["columns"] if c["name"] == "territory")
    assert "type" not in territory, territory
    assert "foreign_key" in territory.get("constraints", []), territory
    assert "examples" not in territory, territory

    rels = doc.get("relationships", [])
    assert any(r["join"] == "Otter.territory = Territory.id" for r in rels), rels

    assert any("NO ID EXAMPLES" in m for m in gen_data_dict.LOSS), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


ID_NO_EXAMPLES_SCHEMA = """
    id: https://example.org/idnoex
    name: idnoex_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Widget:
        description: A class whose identifier slot is a plain integer with no
          example values.
        attributes:
          id:
            identifier: true
            range: integer
          label:
            range: string
            examples:
              - value: foo
              - value: bar
"""


def test_plain_id_with_no_examples_is_typeless(data_dict_bin):
    """A plain number(id) primary key with no examples must also fall back to
    typeless rather than being re-typed to number(quantity), which would strip
    id-semantics from the identifier."""
    import yaml as _yaml

    out = _generate_from_text(ID_NO_EXAMPLES_SCHEMA)
    doc = _yaml.safe_load(out)

    widget = next(t for t in doc["tables"] if t["name"] == "Widget")
    id_col = next(c for c in widget["columns"] if c["name"] == "id")
    assert "type" not in id_col, id_col
    assert "primary_key" in id_col.get("constraints", []), id_col
    assert "examples" not in id_col, id_col

    assert any("NO ID EXAMPLES" in m for m in gen_data_dict.LOSS), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


DATE_NO_BOUNDS_SCHEMA = """
    id: https://example.org/dateunbounded
    name: dateunbounded_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Event:
        description: A class with a date slot that declares no bounds.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: e1
              - value: e2
          happened_on:
            range: date
"""


def test_date_without_bounds_gets_unbounded_range(data_dict_bin):
    import math
    import yaml as _yaml

    out = _generate_from_text(DATE_NO_BOUNDS_SCHEMA)
    doc = _yaml.safe_load(out)

    event = next(t for t in doc["tables"] if t["name"] == "Event")
    col = next(c for c in event["columns"] if c["name"] == "happened_on")
    assert col["type"] == "date", col
    lo, hi = col["range"]
    assert math.isinf(lo) and lo < 0, col
    assert math.isinf(hi) and hi > 0, col
    assert any("UNBOUNDED RANGE" in m for m in gen_data_dict.LOSS), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


PARTIAL_RANGE_SCHEMA = """
    id: https://example.org/partialrange
    name: partialrange_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Measurement:
        description: A quantity slot with only a lower bound declared.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: m1
              - value: m2
          score:
            range: float
            unit:
              ucum_code: kg
            minimum_value: 0
"""


def test_range_with_only_minimum_fills_upper_infinity(data_dict_bin):
    import math
    import yaml as _yaml

    out = _generate_from_text(PARTIAL_RANGE_SCHEMA)
    doc = _yaml.safe_load(out)

    meas = next(t for t in doc["tables"] if t["name"] == "Measurement")
    col = next(c for c in meas["columns"] if c["name"] == "score")
    lo, hi = col["range"]
    assert lo == 0, col
    assert math.isinf(hi) and hi > 0, col
    assert any("PARTIAL RANGE" in m for m in gen_data_dict.LOSS), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


PLAIN_NUMBER_SCHEMA = """
    id: https://example.org/plainnumber
    name: plainnumber_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Sample:
        description: A plain numeric slot with no unit and no examples.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: s1
              - value: s2
          count:
            range: integer
"""


def test_number_without_examples_retyped_to_quantity(data_dict_bin):
    import math
    import yaml as _yaml

    out = _generate_from_text(PLAIN_NUMBER_SCHEMA)
    doc = _yaml.safe_load(out)

    sample = next(t for t in doc["tables"] if t["name"] == "Sample")
    col = next(c for c in sample["columns"] if c["name"] == "count")
    assert col["type"] == "number(quantity)", col
    lo, hi = col["range"]
    assert math.isinf(lo) and lo < 0, col
    assert math.isinf(hi) and hi > 0, col
    assert "examples" not in col, col
    assert any("NUMERIC NO EXAMPLES" in m for m in gen_data_dict.LOSS), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


STRING_NO_EXAMPLES_SCHEMA = """
    id: https://example.org/stringnoex
    name: stringnoex_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Note:
        description: A string slot with no example values.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: n1
              - value: n2
          body:
            range: string
"""


def test_string_without_examples_gets_placeholder(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(STRING_NO_EXAMPLES_SCHEMA)
    doc = _yaml.safe_load(out)

    note = next(t for t in doc["tables"] if t["name"] == "Note")
    col = next(c for c in note["columns"] if c["name"] == "body")
    assert col["examples"] == [gen_data_dict.PLACEHOLDER_EXAMPLE], col
    assert any("PLACEHOLDER EXAMPLES" in m for m in gen_data_dict.LOSS), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


# ---------------------------------------------------------------------------
# Bug A: a class-valued slot whose target is abstract/mixin (never emitted as
# a table) must NOT become a dangling foreign_key/relationship.
# ---------------------------------------------------------------------------

ABSTRACT_TARGET_SCHEMA = """
    id: https://example.org/abstracttarget
    name: abstracttarget_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    classes:
      Base:
        abstract: true
        description: An abstract class with an identifier; never emitted as a table.
        attributes:
          id:
            identifier: true
            range: string
      Child:
        description: A concrete class whose single-valued slot ranges over the abstract Base.
        attributes:
          id:
            identifier: true
            range: string
            examples:
              - value: c1
              - value: c2
          base_ref:
            range: Base
            examples:
              - value: b1
              - value: b2
"""


def test_fk_to_abstract_class_target_is_plain_string(data_dict_bin):
    """A polymorphic reference to an abstract/mixin class (never emitted as a
    table, e.g. biolink attribute.has_attribute_type -> ontology_class) cannot
    be expressed as a foreign key in the flattened relational model: the
    target table simply doesn't exist. Must drop to a plain string column
    with no foreign_key constraint and no relationships[] entry."""
    import yaml as _yaml

    out = _generate_from_text(ABSTRACT_TARGET_SCHEMA)
    doc = _yaml.safe_load(out)

    # Base is abstract -> not emitted as a table at all.
    assert not any(t["name"] == "Base" for t in doc["tables"]), doc["tables"]

    child = next(t for t in doc["tables"] if t["name"] == "Child")
    col = next(c for c in child["columns"] if c["name"] == "base_ref")
    assert col["type"] == "string", col
    assert "foreign_key" not in col.get("constraints", []), col

    assert doc.get("relationships", []) == [], doc.get("relationships")

    assert any(
        "base_ref" in m and "abstract" in m and "relationship lost" in m
        for m in gen_data_dict.LOSS
    ), gen_data_dict.LOSS

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


def test_fk_to_concrete_class_target_is_still_valid_fk(data_dict_bin):
    """Regression: a class-valued slot whose target IS a concrete table (has
    an identifier, is single-valued, and is emitted as a table) must still
    become a valid foreign_key + relationships[] entry."""
    import yaml as _yaml

    out = _generate_from_text(FK_INT_ID_SCHEMA)
    doc = _yaml.safe_load(out)

    otter = next(t for t in doc["tables"] if t["name"] == "Otter")
    territory = next(c for c in otter["columns"] if c["name"] == "territory")
    assert territory["type"] == "number(id)", territory
    assert "foreign_key" in territory.get("constraints", []), territory

    rels = doc.get("relationships", [])
    assert any(r["join"] == "Otter.territory = Territory.id" for r in rels), rels

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


# ---------------------------------------------------------------------------
# Bug B: a subset with no description must not yield an empty-string
# glossary entry (Q-1-11 rejects `name: ''`).
# ---------------------------------------------------------------------------

GLOSSARY_MIXED_SCHEMA = """
    id: https://example.org/glossarymixed
    name: glossarymixed_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    subsets:
      no_description_subset: {}
      described_subset:
        description: "A subset with a description."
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

GLOSSARY_ALL_EMPTY_SCHEMA = """
    id: https://example.org/glossaryallempty
    name: glossaryallempty_test
    default_range: string
    prefixes:
      linkml: https://w3id.org/linkml/
    imports:
      - linkml:types
    subsets:
      no_description_subset: {}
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


def test_subset_with_description_appears_in_glossary(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(GLOSSARY_MIXED_SCHEMA)
    doc = _yaml.safe_load(out)

    assert doc["glossary"]["described_subset"] == "A subset with a description.", doc.get(
        "glossary"
    )

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


def test_subset_without_description_is_omitted_from_glossary(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(GLOSSARY_MIXED_SCHEMA)
    doc = _yaml.safe_load(out)

    assert "no_description_subset" not in doc.get("glossary", {}), doc.get("glossary")

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output


def test_glossary_key_omitted_when_all_subsets_lack_descriptions(data_dict_bin):
    import yaml as _yaml

    out = _generate_from_text(GLOSSARY_ALL_EMPTY_SCHEMA)
    doc = _yaml.safe_load(out)

    assert "glossary" not in doc, doc.get("glossary")

    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output
