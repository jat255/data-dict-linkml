#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "linkml-runtime",
#     "pyyaml",
# ]
# ///
"""gen-data-dict: a proof-of-concept LinkML -> data-dict.yaml generator.

Emits the *relational projection* of a LinkML schema as a data-dict.yaml
($version 0.1.0).

Built against the data-dict CLI 0.0.1, tidyverse/data-dict commit
c146baec42fceb360252d7670663bddb1f6dcfc7 (installed from main; no tagged
releases yet). data-dict is early and still changing, so the S07 type rules
below and this output may not hold on newer commits.

Each data-dict column type wants a specific representation (per data-dict's
validate_spec.rs, rule S07), and LinkML supplies each one:

    enum         -> `values`                 from `permissible_values`
    boolean      -> none of the three        trivially
    range types  -> `range: [min, max]`      from `minimum_value`/`maximum_value`
      (number(ordinal|quantity), date, datetime)
    example types-> NON-EMPTY `examples`      from slot `examples:` (use
      (string, number, number(id))            `slot_usage` for per-table values)

Where the schema omits an `examples:` list or a bound, the generator fills it
HONESTLY rather than dropping the column to typeless or inventing real-looking
data: an absent range bound becomes the matching infinity (`[-.inf, +.inf]`,
which data-dict reads as "observed min/max unknown"); an example-less
`number` column is re-typed to `number(quantity)` with an unbounded range; an
example-less string column gets an obviously-fake placeholder marker. The one
exception is `number(id)`: re-typing an identifier/FK column would break the
FK-to-target-identifier type agreement (validate-spec does not type-check
join sides, so the break would pass silently), and there is no honest numeric
value to invent for an id, so an example-less `number(id)` column DOES drop to
typeless (name only, no `type`) instead. Each fill is recorded as a loss
(UNBOUNDED/PARTIAL RANGE, NUMERIC NO EXAMPLES, NO ID EXAMPLES, PLACEHOLDER
EXAMPLES) so the gap is visible; annotate the LinkML to close it.

Losses data-dict has no concept for:
  * URIs / prefixes / ontology mappings -> dropped.
  * Inheritance: abstract/mixin classes are NOT tables; their slots are
    FLATTENED into each concrete descendant via class_induced_slots().
Both are reported to stderr as a "lossiness log".

Also: a class-valued slot becomes a foreign_key column + a relationships[] entry,
and identifier columns are hoisted to the front of each table.

Usage:
    python gen_data_dict.py SCHEMA.yaml > data-dict.yaml
    python gen_data_dict.py SCHEMA.yaml --emit-source > data-dict.test.yaml

--emit-source adds a `source: {parquet: <table>.parquet}` pointer to each table
(convention: lowercased class name), so `validate-meta`/`validate-data` can find
the files. The default (no flag) stays portable and source-free.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import OrderedDict

import yaml
from linkml_runtime import SchemaView


# ---------------------------------------------------------------------------
# YAML emission: keep insertion order, block style, no aliases.
# ---------------------------------------------------------------------------
class _OrderedDumper(yaml.SafeDumper):
    pass


def _dict_representer(dumper, data):
    return dumper.represent_mapping(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, data.items())


_OrderedDumper.add_representer(OrderedDict, _dict_representer)
_OrderedDumper.ignore_aliases = lambda *_a: True  # type: ignore[assignment]


LOSS: list[str] = []

# (original -> cleaned) name pairs already logged as a loss this generate()
# run. Reset at the start of generate() (see there); NOT cleared alongside
# LOSS, since LOSS is owned/cleared by callers, not by generate() itself.
_NAME_NORMALIZATIONS: set = set()


def note_loss(msg: str) -> None:
    LOSS.append(msg)


def _clean_name(name) -> str:
    """Collapse all internal whitespace (including embedded newlines) to single
    underscores. Upstream spreadsheet-to-LinkML artifacts sometimes produce
    slot/class names like 'period_start\\n\\n  start'; a raw newline dropped
    into a data-dict name or `join: "A.slot = B.id"` expression breaks the
    parser (S04).

    Empirically (verified against `data-dict validate-spec`), a plain `name:`
    field tolerates internal spaces fine (it's matched as an opaque string),
    but a `join`/`assert` expression's identifier grammar does NOT: a bare
    multi-word identifier like `Parent.weird name` fails to parse (still S04),
    and no quoting mechanism (double quotes, backticks, brackets, backslash)
    is accepted for such identifiers either. So whitespace must be collapsed
    to something that is never itself whitespace -- an underscore -- not
    merely collapsed to a single space, or names that participate in a join
    would still break it. Ordinary underscore/single-word names pass through
    unchanged (idempotent).

    Every genuine (original -> cleaned) change is itself a fidelity loss --
    the emitted name silently diverges from the schema's declared name -- so
    it is recorded via note_loss(), once per distinct pair per generate()
    run (see _NAME_NORMALIZATIONS)."""
    original = str(name)
    cleaned = "_".join(original.split())
    if cleaned != original:
        pair = (original, cleaned)
        if pair not in _NAME_NORMALIZATIONS:
            _NAME_NORMALIZATIONS.add(pair)
            note_loss(
                f"name '{original}' normalized to '{cleaned}' (whitespace "
                f"collapsed to '_' for data-dict join-identifier compatibility)"
            )
    return cleaned


# ---------------------------------------------------------------------------
# data-dict type system (from validate_spec.rs).
# ---------------------------------------------------------------------------
RANGE_TYPES = {"number(ordinal)", "number(quantity)", "date", "datetime"}
EXAMPLE_TYPES = {"string", "number", "number(id)"}  # boolean/enum handled apart

# An obviously-fake marker for an example-type column the source under-annotated.
# data-dict requires non-empty `examples` on string columns, but a schema-only
# conversion has no observed data; this stands in without looking real.
PLACEHOLDER_EXAMPLE = "<unknown: schema-only conversion, no example data>"

_NUMERIC = {"integer", "float", "double", "decimal"}

# data-dict's S17 rule (verified empirically against `data-dict validate-spec`,
# not guessed): a `version.number` must be exactly three dot-separated numeric
# components, with an optional pre-release/build suffix introduced by `-` or
# `+` (semver-ish). "1.2.3", "1.2.0", "01.2.3", "1.2.3-alpha", "1.2.3+build",
# and "1.2.3-rc.1" all pass; "1.2", "1", "v1.2.3", "1.2.3.4", and "1.a.3" all
# fail S17.
#
# The trailing anchor is `\Z`, not `$`: in Python (non-MULTILINE), `$` matches
# immediately before a trailing '\n', so a bare `$` would let "1.2.3\n" pass
# this check even though data-dict itself rejects it (bug #5 follow-up). `\Z`
# only matches the true end of the string, closing that gap.
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+([-+].*)?\Z")


def _is_valid_dd_version(v) -> bool:
    return bool(_VERSION_RE.match(str(v)))


def map_type(sv: SchemaView, slot, is_enum: bool) -> str:
    if is_enum:
        return "enum"
    rng = slot.range or sv.schema.default_range or "string"
    if slot.identifier and rng in _NUMERIC:
        return "number(id)"
    if rng in _NUMERIC:
        return "number(quantity)" if slot.unit else "number"
    if rng == "boolean":
        return "boolean"
    if rng == "date":
        return "date"
    if rng == "datetime":
        return "datetime"
    if rng == "string":
        return "string"
    note_loss(f"slot '{slot.name}': range '{rng}' has no data-dict type; mapped to string")
    return "string"


_NOT_NUMERIC = object()  # sentinel: example could not be coerced to a number


def _coerce_example(dd_type, val):
    """LinkML Example.value is always a string; give numeric columns real numbers.

    For numeric dd_types, a value that cannot be coerced to a number (including
    an empty-string placeholder or a borrowed enum word) is dropped rather than
    passed through verbatim -- a literal string in a numeric `examples:` list
    trips data-dict's S12 check.
    """
    if dd_type in ("number", "number(id)", "number(ordinal)", "number(quantity)"):
        try:
            return int(val) if "." not in str(val) else float(val)
        except (TypeError, ValueError):
            return _NOT_NUMERIC
    return val


def build_column(sv, cls_name, slot, enums, classes, relationships, concrete_tables):
    col = OrderedDict()
    col["name"] = _clean_name(slot.name)
    if slot.title:
        col["label"] = slot.title
    if slot.description:
        col["description"] = slot.description

    rng = slot.range
    is_enum = rng in enums
    is_fk = rng in classes

    # A class-valued slot becomes a foreign_key column + relationships[] entry
    # ONLY when a VALID data-dict relationship can be formed: the target class
    # IS a concrete table (not abstract/mixin/tree_root), HAS an identifier
    # slot, AND the slot is single-valued (a clean many-to-one, e.g.
    # Otter.territory -> Territory.id). Otherwise we cannot express the
    # reference in the flattened relational model without emitting a spec that
    # fails validate-spec (dangling foreign_key -> S01/S03; join to a
    # nonexistent table -> S02; parent-side multivalued one-to-many -> S06),
    # so we drop the FK/relationship and emit a plain string column, recording
    # the loss.
    valid_fk = False
    tid = None
    if is_fk:
        tid = sv.get_identifier_slot(rng)
        no_identifier = tid is None
        not_a_table = rng not in concrete_tables
        if not_a_table:
            # A polymorphic reference to an abstract/mixin class (e.g. biolink
            # attribute.has_attribute_type -> ontology_class): the target is
            # never emitted as a table, so a foreign_key/join would dangle
            # (S01/S02) no matter what the identifier/multivaluedness look
            # like. Report this precisely instead of falling through to the
            # less specific checks below.
            note_loss(
                f"class-valued slot '{cls_name}.{slot.name}' -> target '{rng}' is abstract "
                f"/ not emitted as a table (polymorphic reference); data-dict cannot "
                f"express it in the flattened model, emitted as string (relationship lost)"
            )
        elif no_identifier and slot.multivalued:
            note_loss(
                f"class-valued slot '{cls_name}.{slot.name}' -> target '{rng}' has no "
                f"identifier and is multivalued (one-to-many containment); data-dict "
                f"cannot form a foreign key or express a parent-side multivalued FK in "
                f"the flattened model, emitted as string (relationship lost)"
            )
        elif no_identifier:
            note_loss(
                f"class-valued slot '{cls_name}.{slot.name}' -> target '{rng}' has no "
                f"identifier; cannot form a data-dict foreign key, emitted as string "
                f"(relationship lost)"
            )
        elif slot.multivalued:
            note_loss(
                f"class-valued slot '{cls_name}.{slot.name}' is multivalued "
                f"(one-to-many containment); data-dict cannot express a parent-side "
                f"multivalued FK in the flattened model, emitted as string "
                f"(relationship lost)"
            )
        else:
            valid_fk = True

    if is_fk and not valid_fk:
        # A class-valued slot with no valid FK still ranges over a class name,
        # which map_type() cannot resolve to a data-dict type; it would emit a
        # second, generic loss note on top of the precise one above. Set the
        # fallback type directly instead.
        dd_type = "string"
    elif valid_fk:
        # A foreign key carries the data-dict type of the identifier it
        # references, so the FK column and the target's primary key agree
        # (a string CURIE id -> string FK; an integer id -> number(id) FK).
        dd_type = map_type(sv, tid, is_enum=False)
    else:
        dd_type = map_type(sv, slot, is_enum)
    col["type"] = dd_type

    # Constraints ----------------------------------------------------------
    constraints = []
    if slot.identifier:
        constraints.append("primary_key")
    if valid_fk:
        constraints.append("foreign_key")
    if slot.required:
        constraints.append("required")
    if constraints:
        col["constraints"] = constraints

    # Units (quantity only) ------------------------------------------------
    if slot.unit and getattr(slot.unit, "ucum_code", None):
        col["units"] = slot.unit.ucum_code

    # Report facets with no home ------------------------------------------
    if slot.pattern:
        note_loss(f"slot '{slot.name}': regex pattern dropped (no data-dict equivalent)")
    if getattr(slot, "any_of", None) or getattr(slot, "all_of", None):
        note_loss(f"slot '{slot.name}': logical constraint dropped")

    # Representation: EXACTLY the one data-dict requires for this type ------
    # LinkML stores Example.value as a string; coerce to the column's type so
    # data-dict sees numbers as numbers (matches the clean-two-tables fixture).
    examples = [
        v
        for v in (
            _coerce_example(dd_type, e.value)
            for e in (slot.examples or [])
            if e.value is not None
        )
        if v is not _NOT_NUMERIC
    ]

    if dd_type == "enum":
        pvs = sv.get_enum(rng).permissible_values
        if not pvs:
            # A dynamic / reachable_from enum with no materialized permissible
            # values would emit `values: []`, which fails S07. Treat it as a
            # string hole and mark it with a placeholder (Change 3 string path).
            col["type"] = "string"
            col["examples"] = [PLACEHOLDER_EXAMPLE]
            note_loss(
                f"PLACEHOLDER EXAMPLES: column '{cls_name}.{slot.name}' (enum with no "
                f"permissible values) supplies none in the source; emitted as a string "
                f"placeholder marker (dynamic/reachable_from enum, no values to enumerate)."
            )
        elif any(pv.description or pv.title for pv in pvs.values()):
            col["values"] = OrderedDict(
                (k, pv.title or pv.description or k) for k, pv in pvs.items()
            )
        else:
            col["values"] = list(pvs.keys())

    elif dd_type == "boolean":
        pass  # must carry none of values/range/examples

    elif dd_type in RANGE_TYPES:
        # data-dict `range` describes *observed* min/max (a warning, not a
        # constraint). A schema-only conversion has no observed data, so an
        # absent bound is filled with the matching infinity rather than
        # dropping the column to typeless -- honest ("unbounded"), not invented.
        lo = slot.minimum_value
        hi = slot.maximum_value
        if lo is not None and hi is not None:
            col["range"] = [lo, hi]
        elif lo is not None or hi is not None:
            if lo is None:
                lo = float("-inf")
                filled = "-inf"
            else:
                hi = float("inf")
                filled = "+inf"
            note_loss(
                f"PARTIAL RANGE: column '{cls_name}.{slot.name}' ({dd_type}) declares "
                f"only one bound; missing side filled with {filled}."
            )
            col["range"] = [lo, hi]
        else:
            col["range"] = [float("-inf"), float("inf")]
            note_loss(
                f"UNBOUNDED RANGE: column '{cls_name}.{slot.name}' ({dd_type}) has no "
                f"declared bounds; emitted [-.inf, +.inf] (data-dict range describes "
                f"observed data, absent in a schema-only conversion)."
            )

    else:  # EXAMPLE_TYPES: string, number, number(id)
        if examples:
            col["examples"] = examples
        elif dd_type == "number(id)":
            # No honest "unknown" numeric value exists for an identifier, and
            # unlike a plain number(quantity) hole, re-typing here is actively
            # wrong: a FK column carries the data-dict type of the identifier
            # it joins to (see valid_fk above), so clobbering an id-typed
            # column to number(quantity) would make the FK and the target's
            # primary key disagree in type -- a silent break of the FK/PK
            # type-matching guarantee that validate-spec does NOT catch (it
            # doesn't type-check join sides). Fall back to the spec-sanctioned
            # typeless column instead: a column may be listed with only its
            # `name` and no `type`, "acknowledging the column without
            # describing it" -- never representation-checked, so this is
            # honest rather than invented. Constraints (primary_key/
            # foreign_key) and any relationships[] entry are unaffected.
            col.pop("type", None)
            note_loss(
                f"NO ID EXAMPLES: column '{cls_name}.{slot.name}' (number(id)) has no "
                f"example values; emitted typeless (acknowledged, not described) -- cannot "
                f"fabricate identifiers or re-type without breaking key/FK type agreement."
            )
        elif dd_type == "number":
            # No honest "unknown" numeric value exists (a string placeholder
            # fails S12; any number would look real), so keep it numeric by
            # re-typing to number(quantity) with an unbounded observed range.
            col["type"] = "number(quantity)"
            col["range"] = [float("-inf"), float("inf")]
            note_loss(
                f"NUMERIC NO EXAMPLES: column '{cls_name}.{slot.name}' ({dd_type}) has no "
                f"example values in the source; re-typed to number(quantity) with unbounded "
                f"range (data-dict examples describe observed data, absent here)."
            )
        else:  # string
            col["examples"] = [PLACEHOLDER_EXAMPLE]
            note_loss(
                f"PLACEHOLDER EXAMPLES: column '{cls_name}.{slot.name}' (string) has no "
                f"example values in the source; emitted a placeholder marker (data-dict "
                f"examples describe observed data, absent here)."
            )

    # Foreign key -> relationships[] ---------------------------------------
    # Only valid single-valued FKs to an identified target reach here (see the
    # valid_fk gate above), so this is always a clean many-to-one join whose
    # left side is the FK-bearing data column and right side the target's
    # identifier / primary_key.
    if valid_fk:
        relationships.append(
            OrderedDict(
                join=f"{_clean_name(cls_name)}.{_clean_name(slot.name)} = "
                     f"{_clean_name(rng)}.{_clean_name(tid.name)}",
                cardinality="many-to-one",
                description=f"Each {_clean_name(cls_name)} references a {_clean_name(rng)}.",
            )
        )

    return col


def _ordered_slots(sv, cls_name):
    """Induced slots (inherited flattened in), identifier hoisted to front."""
    slots = list(sv.class_induced_slots(cls_name))
    slots.sort(key=lambda s: (not bool(s.identifier),))  # identifier first, stable
    return slots


def generate(schema_path, emit_source=False):
    _NAME_NORMALIZATIONS.clear()
    sv = SchemaView(schema_path)
    schema = sv.schema

    enums = set(sv.all_enums().keys())
    all_classes = sv.all_classes()
    class_names = set(all_classes.keys())
    # Tables = concrete classes. Abstract/mixin are flattened into descendants;
    # a tree_root container is a document wrapper, not a table.
    concrete = [
        n for n, c in all_classes.items()
        if not c.abstract and not c.mixin and not c.tree_root
    ]
    concrete_tables = set(concrete)

    doc = OrderedDict()
    doc["$version"] = "0.1.0"
    # $learn_more points at the data-dict spec (a constant), so always emit it;
    # a schema `see_also` may override the default. Clears warning S09.
    doc["$learn_more"] = schema.see_also[0] if schema.see_also else "http://data-dict.tidyverse.org/"
    doc["name"] = schema.name
    if schema.title:
        doc["label"] = schema.title
    if schema.description:
        doc["description"] = schema.description

    relationships = []
    tables = []
    for cls_name in concrete:
        cls = all_classes[cls_name]
        table = OrderedDict()
        table_name = _clean_name(cls_name)
        table["name"] = table_name
        if cls.title:
            table["label"] = cls.title
        if cls.description:
            table["description"] = cls.description
        if emit_source:
            # A location pointer, not data. Convention: lowercased class name.
            # Use the already-sanitized table name, not the raw cls_name, so a
            # class name with embedded whitespace can't leak a raw space/
            # newline into the parquet path.
            table["source"] = OrderedDict(parquet=f"{table_name.lower()}.parquet")
        table["columns"] = [
            build_column(sv, cls_name, s, enums, class_names, relationships, concrete_tables)
            for s in _ordered_slots(sv, cls_name)
        ]
        tables.append(table)

    doc["tables"] = tables
    if relationships:
        doc["relationships"] = relationships

    # A subset with no description would emit `name: ''`, which data-dict
    # rejects (Q-1-11: "Expected string, got null" on the empty value). Only
    # include subsets that actually have a (non-empty) description; if none
    # remain, omit the `glossary` key entirely rather than emit `{}`.
    subsets = sv.all_subsets()
    glossary = OrderedDict((n, s.description) for n, s in subsets.items() if s.description)
    if glossary:
        doc["glossary"] = glossary

    if schema.version:
        if _is_valid_dd_version(schema.version):
            doc["version"] = OrderedDict(number=schema.version)
        else:
            note_loss(
                f"schema version '{schema.version}' is not a valid data-dict "
                f"version number (needs three dot-separated numeric "
                f"components, e.g. '1.2.3', optionally with a -/+ "
                f"pre-release/build suffix); version block omitted"
            )

    if schema.prefixes:
        note_loss("schema prefixes/URIs dropped (data-dict has no URI concept)")
    for n, c in all_classes.items():
        if c.abstract or c.mixin:
            note_loss(f"class '{n}': abstract/mixin flattened away (inheritance lost)")

    return yaml.dump(doc, Dumper=_OrderedDumper, sort_keys=False, default_flow_style=False)


def main():
    ap = argparse.ArgumentParser(description="Generate data-dict.yaml from a LinkML schema.")
    ap.add_argument("schema")
    ap.add_argument(
        "--emit-source",
        action="store_true",
        help="Emit a `source: {parquet: <table>.parquet}` pointer per table.",
    )
    args = ap.parse_args()

    sys.stdout.write(generate(args.schema, emit_source=args.emit_source))
    if LOSS:
        print("\n# ---- lossiness log (stderr) ----", file=sys.stderr)
        for msg in LOSS:
            print(f"# LOSS: {msg}", file=sys.stderr)


if __name__ == "__main__":
    main()
