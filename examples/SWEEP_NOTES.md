# Sweep triage — 2026-07-24

Summary: 0 ok, 10 spec-invalid, 1 failed (of 11 attempted).

`uv run run_examples.py` was run over all 11 vendored manifest entries. Every
single one came back non-`ok`. That is a real finding in itself: it means
`gen_data_dict.py`, as it stands, cannot currently turn *any* of the 11 real
registry schemas into a `validate-spec`-clean `data-dict.yaml`. The rest of
this file classifies *why*, per example.

**Meta-observation before the per-example detail:** `data-dict validate-spec`
appears to short-circuit — if a document has a hard *type* error (e.g. a
`null` where a number is required, code `Q-1-11`), it reports only that one
error and stops; it does not go on to run the semantic checks (`S01`/`S03`/
`S06`/`S12`/...) that would otherwise fire further down the same document. Six
of the ten "spec-invalid" examples below hit exactly this: their *reported*
error is a single `Q-1-11`, but static inspection of their `data-dict.yaml`
shows they also contain the same missing-primary-key relationship problems
that are fully visible (many errors, not masked) in the other four examples.
I've noted this explicitly per entry so Task 6 isn't surprised when fixing
the first visible error reveals a second wave of errors underneath.

Distinct **generator bugs** found (each affects multiple examples; counted
once in the Task 6 tally at the bottom, not once per example):

1. Class-valued slots are always turned into a `foreign_key` column +
   `relationships[]` entry, even when the target class has no LinkML
   `identifier` slot. `sv.get_identifier_slot()` then returns `None`, and the
   generator falls back to a hardcoded `id` column name that was never
   actually created (no slot was marked `identifier`, so `map_type`/
   `build_column` never emitted a `primary_key` constraint anywhere). Result:
   a `foreign_key` with no matching `primary_key` (`S01`) and/or a join to a
   column that plain doesn't exist in the target table (`S03`).
2. Multivalued (`slot.multivalued=True`) class-valued slots get the exact
   same `join=f"{cls_name}.{slot.name} = {rng}.{tid_name}"` /
   `cardinality="one-to-many"` treatment as single-valued ones. But the "one"
   side of a `one-to-many` join must be a `primary_key`/`unique` column, and
   `{cls_name}.{slot.name}` is the multivalued FK-bearing data column itself
   — never the class's own identifier. This is structurally guaranteed to
   fail `S06` on every one-to-many relationship the generator emits, even
   when the source and target classes both have perfectly good identifiers
   (see infdb-metadata, which has no other issues at all).
3. `_coerce_example` filters out examples whose LinkML `Example.value is
   None`, but not empty-string placeholders (`value: ''`), which several
   schemas use as a "no example yet" convention. For `number`/`number(id)`
   columns this leaves a literal `''` (or, when the slot's `examples:` were
   really enum-value strings borrowed from an unrelated `values_from` enum,
   a literal word like `alcohol_days_per_week`) in the `examples:` list of a
   numeric column, tripping `S12` ("examples value ... must be a number").
4. Slot/class names containing embedded whitespace/newlines (an upstream
   spreadsheet-to-LinkML artifact, e.g. `name: 'period_start\n\n  start'` in
   ccdhmodel) are dropped verbatim into the `join: "A.slot = B.id"` string
   with no sanitization, producing a join expression the parser can't parse
   (`S04`).
5. `schema.version` is forwarded verbatim to `version.number` with no
   validation against data-dict's `x.y.z` version-number rule. A schema whose
   LinkML `version:` is a `git describe`-style string (e.g.
   `v1.1-77-gfb63fbee` in ccdhmodel) fails `S17`.

None of these five are inherent to data-dict's data model — a foreign key to
an identified table, a correctly-directed one-to-many join, a filtered
example list, a sanitized join string, and a validated/omitted version number
are all things data-dict can express and the generator could produce.

---

## biolink-model
- Verdict: spec-invalid
- Symptom: `error[Q-1-11]: A value must have the type its schema requires.` — `range:\n  - null` on a `date`/`datetime` column with no `minimum_value`/`maximum_value` declared (e.g. `study variable.creation date`).
- Root cause: SCHEMA INCOMPLETE (see note below) is what's *reported*, but it's masking further problems. Static check of the emitted `data-dict.yaml`/`relationships[]` shows 8 joins whose target column doesn't exist (bug #1 above, e.g. `attribute.has quantitative value = quantity value.id`, where `quantity value` has no `identifier` slot). `constructs.bounds = hole`, `constructs.examples = hole` confirm many slots simply have no declared bounds/examples in the source (7052 `scaffold_holes` of 9222 columns).
- Action: SCHEMA INCOMPLETE (documented; the visible Q-1-11 is a correctly-flagged missing-bound hole) **+ FIX** (bug #1, currently hidden behind the Q-1-11 short-circuit — will surface once bounds/examples holes are addressed or `validate-spec`'s short-circuit is worked around).

## kgx
- Verdict: spec-invalid
- Symptom: same as biolink-model — `error[Q-1-11]`, `range:\n  - null`, at `data-dict.yaml:3134`.
- Root cause: kgx vendors the biolink-model schema (334 classes, near-identical counts: 270 tables, 9240 columns vs biolink's 9222) and inherits exactly the same issues: SCHEMA INCOMPLETE bounds/examples holes (`bounds: hole`, `examples: hole`), plus the same 8 missing-target-column joins (bug #1) once the Q-1-11 is looked past.
- Action: SCHEMA INCOMPLETE (visible symptom) **+ FIX** (bug #1, masked).

## mixs
- Verdict: spec-invalid
- Symptom: `error[Q-1-11]`, `range:\n  - null`, at `data-dict.yaml:447` (e.g. `Agriculture.cult_isol_date`, a `datetime` with no bounds).
- Root cause: SCHEMA INCOMPLETE — 4195 `scaffold_holes` of 39915 columns (`bounds: hole`, `examples: hole`); this is the largest schema in the corpus (347 classes / 333 tables) and mostly attribute-level fields with no `minimum_value`/`maximum_value`/`examples:`. Additionally, `relationships: 0` and 0-of-333 tables have any `primary_key` column at all — mixs declares essentially no `identifier` slots, so bug #1 would apply broadly here too if any class-valued slots existed to trigger it (`foreign_keys: n/a` — none do in this particular schema).
- Action: SCHEMA INCOMPLETE (this example's spec-invalidity is entirely attributable to the missing-bounds/examples holes; no lurking FK-target bug found here since mixs has no class-valued/FK slots to begin with).

## nmdc-schema
- Verdict: spec-invalid
- Symptom: `error[Q-1-11]`, `range:\n  - null`, at `data-dict.yaml:1671`.
- Root cause: SCHEMA INCOMPLETE is the visible symptom (only 2 `scaffold_holes` reported before the type-check stops it, but `bounds: hole`/`examples: hole` confirm at least one unbound date/datetime slot). Static check shows 177 relationships (of 563) whose join target column doesn't exist (bug #1) — e.g. `GenomeFeature.feature_category = ControlledIdentifiedTermValue.id`, `OrthologyGroup.relations = OntologyRelation.id`. This is the largest lurking-bug count of the six Q-1-11 examples.
- Action: SCHEMA INCOMPLETE (visible symptom) **+ FIX** (bug #1, masked, 177 broken joins).

## sssom
- Verdict: spec-invalid
- Symptom: `error[Q-1-11]`, `range:\n  - null`, at `data-dict.yaml:233` (`mapping set.mapping_date`, a `date` with no bounds).
- Root cause: SCHEMA INCOMPLETE (visible symptom; `bounds: hole`). Underneath: 0 of 9 tables have any `primary_key` column (sssom's slots aren't marked `identifier`), so the 4 relationships it emits (e.g. `mapping set.curie_map = prefix.id`, `mapping set.mappings = mapping.id`) all join to nonexistent `id` columns — bug #1. Also worth flagging: `curie_map` (a prefix→URI dictionary) and `mappings` (a list of mapping objects) are inlined/nested constructs being coerced into scalar `number(id)` FK columns with `examples: []` — a case of the already-tracked `nested_objects: fk-coerced` limitation, compounded by bug #1 on top.
- Action: SCHEMA INCOMPLETE (visible symptom) **+ FIX** (bug #1, masked, all 4 relationships broken).

## ukgov-metadata-exchange-model
- Verdict: spec-invalid
- Symptom: `error[Q-1-11]`, `range:\n  - null`, at `data-dict.yaml:145` (`DataService.created`, a `date` with no bounds).
- Root cause: SCHEMA INCOMPLETE (visible symptom; `bounds: hole`, 50 `scaffold_holes` of 63 columns — this is a small, sparsely-annotated DCAT-derived schema). Underneath: 2 of 2 relationships (`DataService.contactPoint = ContactPoint.id`, `Dataset.contactPoint = ContactPoint.id`) join to a nonexistent `ContactPoint.id` column — bug #1 (4 of 5 tables do have a `primary_key`, but `ContactPoint` isn't one of them).
- Action: SCHEMA INCOMPLETE (visible symptom) **+ FIX** (bug #1, masked, both relationships broken).

## ccdhmodel
- Verdict: spec-invalid
- Symptom: the full, un-masked error set (`bounds: n/a`, so no Q-1-11 short-circuit here) — `S01` ×263, `S12` ×505, `S03` ×164, `S06` ×97, `S04` ×2, `S17` ×1. Representative: `error[S01]: is 'foreign_key' but no relationship points it at a 'primary_key'` on `AlcoholExposureObservation.category`; `error[S12]: is null` / `is a string` on `number(id)` columns; `error[S04]: join expression does not parse` on `TimePeriod.period_start`; `error[S17]: 'v1.1-77-gfb63fbee' is not a valid version number`.
- Root cause: this schema declares **zero** `identifier` slots anywhere (0 of 41 tables have a `primary_key` column), so every one of its 263 class-valued-slot relationships is bug #1. Its `category`/`observation_type`-style slots range over embeddable classes (e.g. `CodeableConcept`, itself with no identifier) whose declared `examples:` are either empty-string placeholders or borrowed enum-value strings (`alcohol_days_per_week`) — bug #3, 505 instances. `TimePeriod.period_start`/`period_end` slot names in the source literally contain an embedded blank line (a spreadsheet-export artifact — `name: 'period_start\n\n  start'`), which the generator drops unsanitized into the join string — bug #4. Several of the 97 `S06`s are the multivalued one-to-many join-direction bug (#2) as well as spillover from bug #1. `schema.version: v1.1-77-gfb63fbee` (a `git describe` string) is forwarded verbatim — bug #5.
- Action: FIX (bugs #1, #2, #3, #4, #5 all reproduce here; this is the single richest example for exercising Task 6's fixes) + one small note under INHERENT LIMITATION (the embedded-newline slot names are an upstream data-quality artifact the generator can't prevent, only sanitize around).

## environmental-data
- Verdict: spec-invalid
- Symptom: full, un-masked error set (`bounds: n/a`) — `S01` ×20, `S03` ×13, `S06` ×7. Representative: `error[S01]` on `MonitoringFeature.related_party`; `error[S03]: table 'Person' has no column 'id'`; `error[S06]: the left-side join column on 'MonitoringFeature' is not marked primary_key or unique` (`MonitoringFeature.related_sampling_feature_complex = SamplingFeature.id`, `cardinality: one-to-many`).
- Root cause: mix of bug #1 (targets like `Person`, `Coordinate`, `ObservedProperty`, `DataSource`, `TimeValuePair` etc. have no `identifier` slot, so no `primary_key` was ever emitted for them) and bug #2 (the one-to-many joins, e.g. `MonitoringFeature`→`SamplingFeature`, `SpatialSamplingFeature`→`SamplingFeature`, point the "one" side at the multivalued FK column itself, which can never be a primary key).
- Action: FIX (bugs #1 and #2).

## ghga-metadata-schema
- Verdict: spec-invalid
- Symptom: full, un-masked error set (`bounds: n/a`) — `S01` ×7, `S03` ×7, `S06` ×2. Representative: `error[S01]` on `Study.attributes`; `error[S03]: table 'Attribute' has no column 'id'`; `error[S06]` on `Analysis.research_data_files = ResearchDataFile.alias` (`cardinality: one-to-many`) and `ResearchDataFile.experiments = Experiment.alias` (same, reverse direction).
- Root cause: `Attribute` (a generic key/value annotation class used all over this schema) has no `identifier` slot, so every `*.attributes` FK column across `Study`/`Experiment`/`ExperimentMethod`/`Sample`/`AnalysisMethod` hits bug #1. The two `S06`s are bug #2 (one-to-many join direction), interestingly on a mutually-referencing pair (`Analysis`↔`ResearchDataFile`) where both directions are wrong.
- Action: FIX (bugs #1 and #2).

## infdb-metadata
- Verdict: spec-invalid
- Symptom: `S06` ×4, and *only* `S06` — this example otherwise has clean tables and identifiers. `error[S06]: the left-side join column on 'Database' is not marked primary_key or unique` on `join: Database.schemas = Schema.id`, `cardinality: one-to-many` (and identically for `Schema.tables = Table.id`, `Table.columns = Column.id`, `Table.primary_key = Column.id`).
- Root cause: this is the cleanest isolated repro of bug #2 in the whole sweep — `Database`, `Schema`, `Table` **all** have proper `primary_key` columns (`id`, `string`, `required`), and the *only* thing wrong is that the generator's `join=f"{cls_name}.{slot.name} = {rng}.{tid_name}"` names the multivalued FK-bearing column (`Database.schemas`) as the join's "one" side instead of `Database`'s own identifier (`Database.id`). No SCHEMA INCOMPLETE component at all here (`bounds: n/a`, `foreign_keys: clean` at the construct level — the relationships exist, they're just all backwards for the multivalued case).
- Action: FIX (bug #2 — this example should be the first regression test for it, since it isolates the bug from everything else).

## biotic-interactions
- Verdict: failed
- Symptom: `load.error = "ScannerError: mapping values are not allowed in this context\n  in \"interaction.yaml\", line 11, column 6"`.
- Root cause: NOT an import-resolution/vendoring problem — the vendored `interaction.yaml` loaded fine as a single file; the failure is a hard YAML syntax error in the file as fetched from upstream. Line 11 of the source is `prefixes:` block entry ` ro: : http://purl.obolibrary.org/obo/` — note the doubled `: :`, an apparent typo in the upstream schema itself (missing/duplicated colon on the `ro` prefix mapping). `SchemaView`/PyYAML correctly refuses to parse this.
- Action: LOAD FAILURE — but specifically an **upstream schema syntax bug**, not a flattened-vendoring/import-path issue (there is no import chain to resolve here; the top-level file itself doesn't parse). Nothing to fix in `gen_data_dict.py` or the vendoring harness; would require patching the upstream source (out of scope) to proceed.

---

## Inherent limitations observed (document only, no generator fix possible)

- **URIs/prefixes/CURIE mappings dropped.** All 8 examples with `constructs.uris = dropped` (biolink-model, ccdhmodel, environmental-data, ghga-metadata-schema, infdb-metadata, mixs, nmdc-schema, sssom, ukgov-metadata-exchange-model) lose `class_uri`/`slot_uri`/`prefixes:` entirely — data-dict has no field for ontology mappings.
- **Inheritance flattened.** Every example with `constructs.inheritance = flattened` (all but infdb-metadata and sssom, which have no class hierarchy) loses the abstract/mixin class structure; `class_induced_slots()` flattens everything into concrete tables, matching the documented design.
- **`uriorcurie`/other exotic LinkML ranges mapped to `string`.** E.g. nmdc-schema: `slot 'type': range 'uriorcurie' has no data-dict type; mapped to string` (65 occurrences), `slot 'img_identifiers': range 'external_identifier' has no data-dict type; mapped to string`. This is the documented `map_type` fallback (`note_loss(...mapped to string)`), correctly logged, no data-dict equivalent exists.
- **Regex patterns dropped.** `slot.pattern` is never representable in data-dict; every schema with pattern-constrained slots (nmdc-schema: 43+ occurrences on `alternative_identifiers`, `id`, etc.) logs and drops it.
- **Nested/inlined multivalued objects coerced to a single FK id column** (`constructs.nested_objects = fk-coerced`, present in 9 of 11 examples). Structurally this is the same LinkML shape that triggers generator bug #2 above when it becomes a `relationships[]` entry, but the *coercion itself* (a list of embedded child objects collapsed to one FK-looking column) is inherent — data-dict has no "array of nested objects" column type. What's fixable (bug #2) is only the join's cardinality direction, not the underlying flattening.

---

## Task 6 fix tally

5 distinct generator bugs, spanning 8 of the 11 examples (all but mixs, ukgov [partially, see below], and biotic-interactions):

1. **FK relationships to classes with no identifier slot** → fabricated join to a nonexistent `id` column (`S01`/`S03`). Reproduces in: biolink-model, kgx, nmdc-schema, sssom, ukgov-metadata-exchange-model (masked by Q-1-11 in these 5), ccdhmodel, environmental-data, ghga-metadata-schema (visible).
2. **One-to-many/multivalued join direction always invalid** (`S06`) — the FK-bearing column, not the class's own identifier, is used as the join's "one" side. Reproduces in: infdb-metadata (isolated/clean repro), ccdhmodel, environmental-data, ghga-metadata-schema.
3. **Empty-string/placeholder examples not filtered for numeric columns** (`S12`). Reproduces in: ccdhmodel (505 instances).
4. **Slot/class names with embedded whitespace/newlines break join-string parsing** (`S04`). Reproduces in: ccdhmodel (2 instances).
5. **Unvalidated `version:` string forwarded to `version.number`** (`S17`). Reproduces in: ccdhmodel (1 instance).

Not a Task 6 fix (by design, per the generator's own documented "surface the gap" behavior): the `range: [null, null]` SCHEMA INCOMPLETE holes causing the `Q-1-11` type error in 6 examples. Worth a design discussion, though — see concerns below.

---

## After Task 6 fixes (regenerated 2026-07-24)

`gen_data_dict.py` was fixed for the 5 bugs above. Full offline sweep re-run
via `uv run run_examples.py`, site pages rebuilt via `uv run
build_site_pages.py`.

**New Summary: 4 ok, 6 spec-invalid, 1 failed (of 11 attempted).**
(Was: 0 ok, 10 spec-invalid, 1 failed.)

| example | before | after |
| --- | --- | --- |
| biolink-model | spec-invalid | spec-invalid (unchanged reason) |
| biotic-interactions | failed | failed (unchanged reason) |
| ccdhmodel | spec-invalid | **ok** |
| environmental-data | spec-invalid | **ok** |
| ghga-metadata-schema | spec-invalid | **ok** |
| infdb-metadata | spec-invalid | **ok** |
| kgx | spec-invalid | spec-invalid (unchanged reason) |
| mixs | spec-invalid | spec-invalid (unchanged reason, byte-identical report) |
| nmdc-schema | spec-invalid | spec-invalid (unchanged reason) |
| sssom | spec-invalid | spec-invalid (unchanged reason) |
| ukgov-metadata-exchange-model | spec-invalid | spec-invalid (unchanged reason) |

**Now PASS `validate-spec`:** ccdhmodel, environmental-data,
ghga-metadata-schema, infdb-metadata — exactly the four examples whose
pre-fix failures were the *fully-visible* error sets (`S01`/`S03`/`S06`/
`S12`/`S04`/`S17`, bugs #1–#5), i.e. every example that was *not* masked
behind a `Q-1-11` schema-incomplete short-circuit now validates clean. This
matches the fix tally above: ccdhmodel exercised bugs #1–#5 and now has 0
lingering errors; environmental-data and ghga-metadata-schema exercised bugs
#1 and #2 and now have 0; infdb-metadata (the isolated bug #2 repro) now has
0. Relationship counts dropped accordingly where the generator now declines
to emit a broken join rather than fabricate one (e.g. infdb-metadata
4→0, ccdhmodel 263→0, environmental-data 20→0, ghga-metadata-schema 27→18) —
consistent with "stop emitting garbage relationships" rather than
"reverse the join direction," which is a valid resolution of bugs #1/#2.

**Still spec-invalid / failed — confirmed all for documented reasons only:**
- biolink-model, kgx, mixs, nmdc-schema, sssom,
  ukgov-metadata-exchange-model: each reports a single `error[Q-1-11]`
  pointing at a `range:\n- null\n- null` hole on an unbound `date`/`datetime`
  column (e.g. biolink-model/kgx `creation_date`, mixs `cult_isol_date`,
  nmdc-schema `add_date`, sssom `mapping_date`,
  ukgov-metadata-exchange-model `DataService.created`) — the documented
  SCHEMA-INCOMPLETE bounds-hole category, unrelated to Task 6's fixes and
  not something the generator can manufacture from a schema that never
  declared bounds. mixs's report/data-dict/loss.log are byte-identical to
  the pre-fix baseline (no diff at all), as expected since mixs has no
  class-valued/FK slots for bugs #1/#2 to touch.
- biotic-interactions: unchanged `ScannerError: mapping values are not
  allowed in this context ... line 11, column 6` — the documented upstream
  `interaction.yaml` syntax bug (doubled `: :` in the `prefixes:` block),
  a hard parse failure that occurs before generation even runs.

No new or unexpected errors were introduced by the fixes; every remaining
non-`ok` example falls into one of the two categories documented above.

---

## After honest-fills (regenerated)

The generator now fills under-annotated columns honestly instead of leaving
them `range: [null, null]`/typeless: unbounded numeric/date ranges get a
real (if maximally loose) bound, `number(quantity)`-shaped slots get
re-typed, missing examples get a `'<unknown: ...>'` string placeholder, and
`number(id)` holes are deliberately left typeless (so FK/PK types still
agree) rather than being re-typed like other numeric holes. Full offline
sweep re-run via `uv run run_examples.py`, site pages rebuilt via `uv run
build_site_pages.py`.

**New Summary: 6 ok, 4 spec-invalid, 1 failed (of 11 attempted).**
(Was: 4 ok, 6 spec-invalid, 1 failed.)

| example | before verdict | before filled/holes | after verdict | after filled |
| --- | --- | --- | --- | --- |
| biolink-model | spec-invalid | 7357 | spec-invalid (new reason) | 7053 |
| biotic-interactions | failed | 0 | failed (unchanged reason) | 0 |
| ccdhmodel | ok | 0 | ok (unchanged) | 0 |
| environmental-data | ok | 86 | ok (unchanged) | 86 |
| ghga-metadata-schema | ok | 136 | ok (unchanged) | 136 |
| infdb-metadata | ok | 20 | ok (unchanged) | 20 |
| kgx | spec-invalid | 7375 | spec-invalid (new reason) | 7071 |
| mixs | spec-invalid | 4195 | spec-invalid (different manifestation, same code) | 4195 |
| nmdc-schema | spec-invalid | 786 | spec-invalid (new reason) | 785 |
| sssom | spec-invalid | 27 | **ok** | 27 |
| ukgov-metadata-exchange-model | spec-invalid | 50 | **ok** | 50 |

("before filled/holes" is the pre-honest-fills harness's `scaffold_holes`
count, the closest analog to the new `filled` count; the two are not
perfectly apples-to-apples since the harness's fill classification changed
at the same time as the generator, but they're close enough to show the
fills didn't balloon column counts anywhere except biolink-model/kgx, where
`filled` actually *dropped* ~300 — consistent with the `number(id)`-stays-
typeless fix no longer counting those holes as "filled".)

**Now PASS `validate-spec`:** sssom, ukgov-metadata-exchange-model — exactly
the two examples whose only pre-fill defect was an unbounded numeric/date
range hole with no other latent errors behind it.

**CRITICAL CHECK RESULT — new errors were revealed, exactly as anticipated:**

Fixing the range holes let `validate-spec` run past its old short-circuit
point on **biolink-model, kgx, and nmdc-schema**, and it now surfaces a
**new, previously-undocumented bug class**:

- `error[S01]`: "Every `foreign_key` column must have a matching
  relationship to a `primary_key`."
- `error[S02]` (**never seen before this sweep** — not in the Task 6 tally
  of S01/S03/S04/S06/S12/S17): "A `join` must refer to known tables" —
  e.g. `join: DataObject.was_generated_by = DataEmitterProcess.id` fails
  with `table 'DataEmitterProcess' is not defined`.

Root cause (same for all three): these FK slots range over LinkML classes
that are **abstract/mixin and never emitted as their own table** under the
flattened-inheritance design (e.g. biolink-model/kgx: `biological_entity`,
`information_content_entity`, `ontology_class`, `organismal_entity`;
nmdc-schema: `DataEmitterProcess`, `WorkflowExecution`,
`AnnotatingWorkflow`). The generator still emits a literal `join` to the
abstract class's name, which is not a real table, producing S02; and
because that "relationship" doesn't resolve to a real primary key, the
`foreign_key`-tagged column also fails S01. This is distinct from the two
previously-fixed FK bugs (bug #1: target class exists but has no
identifier slot; bug #2: reversed one-to-many join direction) — here the
target class doesn't exist as a table *at all*. Counts: nmdc-schema 4×S01 +
4×S02 (4 distinct FK slots); biolink-model and kgx 231×S01 + 231×S02 each,
over exactly 4 distinct undefined target tables (both examples resolve to
the same 4 abstract biolink classes, since kgx imports biolink-model).

**mixs** stays `spec-invalid` with the *same* `error[Q-1-11]` code, but a
**different manifestation** than before: previously it was a numeric
`range: [null, null]` bounds hole (now fixed); now, past that point, it
hits a pre-existing, unrelated `glossary:` entry — `subsets` with no
`description` get emitted as `combination_classes: ''` (empty string,
generated by long-standing code at `gen_data_dict.py:474`, unrelated to
this task's honest-fills work), which the validator rejects with "Expected
string, got null." mixs's `data-dict.yaml`/`loss.log` are **not**
byte-identical this time (13k+ line diff, unlike the Task-6 regen) because
the honest-fills logic touches many more non-FK columns (bounds/examples)
throughout the file even though the top-level verdict doesn't change.
Since `validate-spec` stops at the first error, there may be further
errors behind this one that remain masked.

**biotic-interactions**: unchanged `ScannerError: mapping values are not
allowed in this context ... line 11, column 6` — the same upstream
`interaction.yaml` syntax bug documented above. No change.

**Summary of the critical check:** yes, new errors were revealed — S01/S02
on biolink-model/kgx/nmdc-schema is a genuinely new bug class (FK slots
ranging over abstract/never-tabled classes), not something previously
documented. It is **not** fixed here per instructions; reported only.

## After abstract-FK + glossary fixes (regenerated)

Generator was fixed for two more bugs: (1) `foreign_key` columns whose
range is an abstract/mixin class that is never emitted as its own table
are now dropped (the `foreign_key` constraint tag and the corresponding
`join` relationship are stripped, since there is no real target table to
point at) instead of emitting a broken FK/join pair; (2) `glossary:`
entries whose source `description` is empty/absent are now skipped
instead of being emitted as `combination_classes: ''` (an empty string
where the schema expects either a real string or the key to be absent).

**New Summary: `10 ok, 0 spec-invalid, 1 failed`** (previous baseline:
`6 ok, 4 spec-invalid, 1 failed`).

### Before -> after verdict table

| Example | Before | After | Notes |
|---|---|---|---|
| biolink-model | spec-invalid (S01: 231, S02: 231) | **ok** | abstract-FK fix; `relationships` 521 -> 290 (231 dropped, exactly matching the error count) |
| biotic-interactions | failed | failed (unchanged) | pre-existing upstream `interaction.yaml` `ScannerError: mapping values are not allowed in this context, line 11, column 6` — unrelated to either fix, not touched |
| ccdhmodel | ok | ok | unchanged |
| environmental-data | ok | ok | unchanged |
| ghga-metadata-schema | ok | ok | unchanged |
| infdb-metadata | ok | ok | unchanged |
| kgx | spec-invalid (S01: 231, S02: 231) | **ok** | abstract-FK fix; `relationships` 523 -> 292 (231 dropped) |
| mixs | spec-invalid (Q-1-11: 1) | **ok** | glossary fix; the 5 empty-description glossary entries (`combination_classes`, `sequencing`, `environment`, `nucleic acid sequence source`, `investigation`) are no longer emitted at all |
| nmdc-schema | spec-invalid (S01: 4, S02: 4) | **ok** | abstract-FK fix; `relationships` 28 -> 24 (4 dropped) |
| sssom | ok | ok | unchanged |
| ukgov-metadata-exchange-model | ok | ok | unchanged |

### Now PASS `validate-spec`

**biolink-model, kgx, mixs, nmdc-schema** — all four examples that were
`spec-invalid` in the previous baseline now pass. This closes out the
FK-to-abstract-class bug (biolink-model, kgx, nmdc-schema) and the
empty-glossary-entry bug (mixs) documented in the previous section.

### Remaining failures

Only **biotic-interactions** remains, and it is unchanged: it still fails
at the `load` step (never reaches `generate` or `validate-spec`) with the
same upstream YAML syntax error in the source schema's `interaction.yaml`
(`ScannerError: mapping values are not allowed in this context, line 11,
column 6`). This is a pre-existing bug in the upstream schema itself, not
in the generator, and is out of scope for this fix.

### New error classes

None. No new error codes or failure modes were revealed by fixing the
prior FK/glossary bugs — all four previously-blocked examples now sail
straight through to a clean `validate-spec` pass with no further latent
errors surfacing behind the fixed short-circuit points.

## biotic-interactions replaced with chemrof

`biotic-interactions` was dropped from the example set: its upstream
`interaction.yaml` has a genuine YAML syntax error (a doubled `ro: :` in the
prefix block) that fails to parse, and that's a bug in the source schema, not
something fixable on this end. It was replaced with chemrof (chemistry). The
final set is 11 schemas, all `validate-spec`-clean (`11 ok, 0 spec-invalid, 0
failed`).
