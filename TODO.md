# TODO

Things worth doing next, in rough priority order. Written against data-dict CLI
`0.0.1` (commit `c146bae`) and spec `$version: 0.1.0`.

## Generator

- [ ] **Carry `slot.pattern` across as a column assertion.** data-dict's `assert`
  mini-language supports `SIMILAR TO '<regex>'`, and a dictionary using it passes
  `validate-spec`, so the pattern doesn't have to be dropped:

  ```yaml
  constraints:
    - assert: "taxon_id IS NULL OR taxon_id SIMILAR TO '^NCBITaxon:\\d+$'"
      description: LinkML pattern carried over.
  ```

  Needs: (a) a compile check before emitting — data-dict uses the Rust `regex`
  crate (RE2: no lookaround, no backreferences) and a bad regex is an S21 *error*
  that fails the whole dictionary; 5 corpus patterns already use lookahead, so the
  fallback is to drop and log as today; (b) an `IS NULL OR` guard on optional
  columns; (c) skip multivalued slots, whose list column has no per-value form.
  Probably worth putting behind a flag (`--emit-patterns`?) until it's proven on
  the whole corpus. See `site/mapping.qmd`, "Regex patterns: expressible, but not
  implemented".

- [ ] **Stop dropping `structured_pattern` silently.** `SchemaView` doesn't
  materialize it and `gen_data_dict.py` only reads `slot.pattern`, so those
  disappear with no loss-log line — 17,855 induced slots in mixs, 327 in
  nmdc-schema. At minimum log them; better, run LinkML's pattern materialization
  (resolving against schema `settings`) before conversion so they become real
  patterns.

- [ ] **Log class-level `rules`.** The generator never reads them, so sssom's
  conditional-requiredness rule (`any_of` over `slot_conditions`) isn't even
  counted as a loss. A table-level `assert` with `CASE WHEN … THEN … END` could
  express that shape; logging comes first.

- [ ] **Consider `any_of` of `equals_string` → `enum` values.** sssom's
  `mapping_justification` is an enum written longhand (8 `equals_string` branches)
  and could become an `enum` column's `values:` list. The union-of-ranges shape
  (ukgov `licence`) stays unrepresentable — one column, one type.

- [ ] **Carry semantics (URIs, prefixes, ontology mappings) in `details`.**
  data-dict has no structured semantic layer, but it does have a documented
  free-text field for exactly this kind of thing. Per the
  [spec](https://data-dict.tidyverse.org/spec.html#name-label-description--details),
  `details` is "a free-text note of any length: the place to carefully record
  everything else," and it's available at all three levels — dataset, table, and
  column. Today all of this is dropped: 1,759 `slot_uri`, 441 `class_uri`, and
  ~1,400 `*_mappings` blocks across the corpus, with a single loss-log line
  (`schema prefixes/URIs dropped`) standing in for the lot.

  Rough shape — a fixed `### Semantics` heading plus `key: value` bullets, so the
  block reads well and is still greppable:

  ```yaml
  $version: 0.1.0
  name: nmdc
  description: …
  details: |
    ### Prefixes

    CURIEs in the per-table and per-column Semantics notes expand as:

    | prefix | expansion |
    | --- | --- |
    | nmdc | https://w3id.org/nmdc/ |
    | dwc | http://rs.tdwg.org/dwc/terms/ |
  tables:
  - name: Biosample
    description: Each row is a biosample.
    details: |
      ### Semantics

      - class_uri: `nmdc:Biosample`
      - exact_mappings: `mixs:Biosample`
    columns:
    - name: taxon_id
      description: NCBI taxon CURIE.
      type: string
      examples: ["NCBITaxon:9606"]
      details: |
        ### Semantics

        - slot_uri: `nmdc:taxon_id`
        - exact_mappings: `dwc:taxonID`
  ```

  That dictionary passes `validate-spec` as written (the only complaint is an S16
  warning that a *single*-table dictionary's `details` belongs at the top level —
  a non-issue for the multi-table conversions, but the one-table case needs to
  hoist).

  Decisions to make:

  - **Flag and default.** Probably `--emit-semantics`, off at first. On mixs or
    biolink this roughly doubles the prose in the file, and `details` is aimed at
    human readers.
  - **How much.** Default to `class_uri` / `slot_uri` / `exact_mappings`; make
    `close_`/`narrow_`/`broad_`/`related_mappings` (560 more blocks, much noisier)
    opt-in.
  - **CURIEs vs. full URIs.** Keep the CURIE as written plus one prefix table at
    the top level — compact, and matches the source. Emit only the prefixes
    actually referenced.
  - **Don't crowd out `description`.** `details` is "everything else," not a
    substitute for the short summary a UI shows. A column with no LinkML
    description still gets no data-dict description.
  - **No round-trip claim.** This is documentation, not a machine contract. A
    stable heading makes it parseable-in-practice, and an agent reading the
    dictionary can resolve terms — but it doesn't reconstruct the LinkML, and
    shouldn't be sold as doing so.
  - **Loss log.** Demote these from "dropped" to "carried as prose" when the flag
    is on, and start logging per-slot `slot_uri`/`mappings` either way — right now
    they're invisible.
  - **Docs.** `site/mapping.qmd` ("Semantics: planned for `details`"),
    `site/findings.qmd`, and the README already announce this as planned. When it
    lands they need to switch from future to present tense and describe what's
    actually emitted.

## Upstream (data-dict)

- [x] **The unreferenceable-names issue — filed as
  [tidyverse/data-dict#137](https://github.com/tidyverse/data-dict/issues/137)**
  (2026-07-25, open). `validate-spec`'s S11 accepts any non-empty name, but
  `join_expr.rs` / `assert_expr.rs` parse `IDENT := [A-Za-z_][A-Za-z0-9_]*` with
  no quoting mechanism, so a legally declared column like `creation date` can
  never be referenced from a join or assertion. The issue proposes either a
  quoting form in the grammar or an S11 check at declaration time. Watch for the
  resolution: if quoting lands, the generator's whitespace-to-underscore name
  normalization can be dropped. Write-up in `site/findings.qmd`, "A data-dict
  inconsistency: unreferenceable names".

- [ ] **Ask whether assertions are meant to run against data.** In 0.0.1 they're
  parsed and type-checked by `validate-spec` (S19/S20/S21) but never evaluated —
  neither `validate_data.rs` nor `data-dict-parquet` reads them. Worth confirming
  that's a not-yet rather than by-design, since it changes what emitting patterns
  as assertions actually buys.

- [ ] **Ask about a home for semantics.** If the `details` convention above proves
  useful, it's worth asking whether data-dict wants a first-class place for
  identifiers/mappings, or considers prose in `details` the right answer for a
  format that deliberately has no semantic layer.
