# LinkML → data-dict

**Rendered docs:** <https://jat255.github.io/data-dict-linkml/>

This is an experiment to find out whether a valid [`data-dict.yaml`](https://data-dict.tidyverse.org/)
file could be generated from a [LinkML](https://linkml.io/) schema, the same way
LinkML already emits JSON Schema, SHACL, Pydantic classes, etc. 
There's a small generator here, `gen_data_dict.py`, that
reads a LinkML schema and generates a valid `data-dict.yaml` schema. 
The output passes all three of data-dict's validators, and the same
dataset checks out under both toolchains.

> [!IMPORTANT]
> **Built against data-dict CLI `0.0.1`, commit
> [`c146bae`](https://github.com/tidyverse/data-dict/commit/c146baec42fceb360252d7670663bddb1f6dcfc7)**
> (installed from `main`; data-dict has no tagged releases yet). The generated
> files target data-dict spec **`$version: 0.1.0`**. data-dict is early and
> still changing, so the type rules, validator behavior, and this generator's
> output may not hold on newer commits.

## Files

| File | What it is |
|------|------------|
| `otters.linkml.yaml` | The source LinkML schema. Has inheritance, an enum, units, a foreign key, and a `tree_root` container. |
| `gen_data_dict.py` | The generator. LinkML schema in, `data-dict.yaml` out. Schema only, no data. |
| `data-dict.yaml` | Generated dictionary, portable (no data-location pointers). |
| `data-dict.test.yaml` | Same thing generated with `--emit-source`, which adds a `source:` pointer per table so the data checks can find the files. |
| `survey.data.yaml` | A data instance in LinkML's nested/object shape, for `linkml validate`. |
| `otter.parquet`, `territory.parquet` | The same rows in columnar form, for data-dict. |
| `make_fixtures.py` | Rebuilds the Parquet files. |
| `loss.log` | What the generator dropped on the way over. |
| `site/` | Quarto site sources (`.qmd`, `_quarto.yml`). `quarto render site` builds `site/_site/`. |
| `TODO.md` | What's left: known gaps in the generator and questions to take upstream. |

## Prerequisites

- [`uv`](https://docs.astral.sh/uv/). It runs the generator and the LinkML CLI
  tools (through `uvx`), so there's nothing to install by hand.
- The `data-dict` CLI. There's no release yet, so build it from source (see [data-dict's docs](https://data-dict.tidyverse.org/) for details). Pinning the commit this repo was built against keeps the results reproducible:
  ```bash
  cargo install --git https://github.com/tidyverse/data-dict \
      --rev c146baec42fceb360252d7670663bddb1f6dcfc7 data-dict-cli
  ```
- [Quarto](https://quarto.org/), if you want to render the site.

## Running the validation

Everything runs from this root directory:

```bash
git clone https://github.com/jat255/data-dict-linkml
cd data-dict-linkml
```

### Part A: the LinkML side

Check the schema, then check a data instance against it.

```bash
# lint the schema
uvx linkml lint otters.linkml.yaml
#   ✓ No problems found

# validate the schema against the LinkML metamodel
uvx linkml validate otters.linkml.yaml
#   No issues found

# validate a data instance against the schema
uvx linkml validate -s otters.linkml.yaml -C Survey survey.data.yaml
#   No issues found
```

That last command checks the nested form in `survey.data.yaml`: enum values,
numeric bounds, and that each otter's `territory: <n>` points at a real Territory.

### Part B: generate the dictionary

```bash
# portable version, for validate-spec
uv run gen_data_dict.py otters.linkml.yaml > data-dict.yaml

# same thing plus source: pointers, for the data-level checks
uv run gen_data_dict.py otters.linkml.yaml --emit-source > data-dict.test.yaml
```

`--emit-source` writes `source: {parquet: <table>.parquet}` into each table.
That's a file path, not data, so the generator still reads nothing. The
generator prints what it couldn't carry across to stderr. For this schema that's
two lines (a dropped URI namespace, and the flattened `NamedThing` parent) and
zero unfilled columns.

### Part C: the data-dict side

```bash
data-dict validate-spec data-dict.yaml        # structure
data-dict validate-meta data-dict.test.yaml   # column names and types vs Parquet
data-dict validate-data data-dict.test.yaml   # values vs constraints
```

All three come back `ok`. If you want to see a validator actually reject
something, bump a `weight` past 45 in `make_fixtures.py`, rerun it, and run
`validate-data` again.

## Summary of findings

Generally speaking, a basic LinkML schema can reliably generate a
data-dict representation without losing a ton of information. For example:
data-dict allows each column to carry `values`, `range`, or `examples`, and
all three map directly from ordinary LinkML slot annotations: 
`permissible_values`, `minimum_value`/`maximum_value`, and
`examples:`. A fully annotated schema is enough on its own.

The bigger snag, and the main finding of this experiment: data-dict's
`range`/`examples` are *descriptive* — the min/max and sample values actually
**observed in the data** — while LinkML's equivalents are optional schema
annotations that most real schemas leave off most of the time (nobody bounds
a date slot or lists example id values in a schema). A schema-only
conversion has no data to observe, so it structurally can't produce a *true*
range or example list for an unannotated column. The generator fills the gap
honestly instead of leaving the column incomplete or inventing believable
values: an unbounded numeric/date range becomes `[-.inf, +.inf]`, an
example-less string gets an unmissable placeholder marker, and an
example-less identifier column is left typeless rather than faked (since
data-dict doesn't type-check a foreign key against the identifier it
targets, and re-typing an id column risks silently breaking that agreement).
Every fill is logged, and shown in the [Examples](https://jat255.github.io/data-dict-linkml/examples.html)
matrix as `filled` — a distinct, honest outcome from `clean`.

Semantic information is not handled quite as cleanly. data-dict has no
structured place for URIs or ontology mappings, so those get dropped for now —
though the plan is to write them into data-dict's free-text `details` field as
prose at a later date (see [`TODO.md`](TODO.md)). It's also flat
(no inheritance, composition, etc.), so a
LinkML abstract parent like `NamedThing` disappears and its fields get copied
down into each table that inherited them. This isn't really a problem, but more
of a consequence of the data-dict design. There are plenty of LinkML generators
(such as the JSON Schema generator) that have to generate concrete representations
of inheritence, so this is fine for data-dict as well. The same flattening
means a foreign key to an *abstract* class (a polymorphic reference) can't
point at any single table either, so it gets dropped too — the biggest such
case in the registry sweep below is 231 relationships lost in each of
biolink-model and kgx.

One interesting thing to note is how foreign keys are handled. LinkML says 
"this slot's value is a `Territory`" (a reference to another object). 
data-dict says "this is an FK column, and here's the join." The generator 
translates between the two, and the FK column's type now matches whatever
the target's own identifier is typed as (a string CURIE id gets a `string`
FK, not a hardcoded `number(id)`). That split is also why there are two copies of the 
data: `survey.data.yaml` is the nested shape
LinkML validates, and the Parquet files are the flat shape data-dict validates.
Same rows either way.

The [Findings](site/findings.qmd) page goes into all of this in more detail.

The generator has also been run across 11 real registry schemas (UK
government metadata, cancer data harmonization, biomedical ontologies,
chemistry, and more) to see how it holds up beyond the otters toy example.
**All 11 schemas now produce a `validate-spec`-clean `data-dict.yaml`**
(`11 ok, 0 spec-invalid, 0 failed`). One schema in the original set,
`biotic-interactions` (ecology), had to be dropped along the way — its
upstream YAML has a genuine syntax bug and never parses — and was replaced
with chemrof, a chemistry schema, so the published 11 is 11 for 11. "Clean"
here often means "clean with a lot of `filled` columns and some dropped
relationships" rather than "converted with nothing lost" — see the
[Findings](site/findings.qmd) page and the [Examples](https://jat255.github.io/data-dict-linkml/examples.html)
page for the honest per-schema numbers, or the `examples/` directory
(`examples/SWEEP_NOTES.md` has the full triage across all three rounds of
fixes).

## Docs site

```bash
quarto render site      # builds site/_site/
quarto preview site     # local preview with live reload
```
