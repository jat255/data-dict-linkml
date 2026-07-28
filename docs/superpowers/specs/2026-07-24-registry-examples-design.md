# Design: Stress-testing the LinkML → data-dict generator across registry schemas

Date: 2026-07-24
Repo: `jat255/data-dict-linkml`

## Purpose

The repo currently proves the `gen_data_dict.py` generator on one hand-built
schema (otters). This project runs the generator against 12 real, non-trivial
LinkML schemas pulled from public sources across a range of domains, to find
where it breaks or loses information, document those gaps honestly, and surface
them on the site.

This is both a **hardening** exercise and a **showcase**. We push the generator
against real, complicated schemas to find and fix where it breaks or loses
information — and, just as importantly, to demonstrate where it already works
well on non-trivial input. Failures and lossy conversions are documented
honestly rather than hidden; clean conversions of complex, multi-domain schemas
are highlighted as evidence the approach scales beyond the toy otters example,
which stays as the canonical happy-path walkthrough.

## Goal (from the request)

1. At least 10 conversions to data-dict format, across a range of domains, from
   projects with complete, greater-than-trivial LinkML schemas.
2. A directory of examples.
3. On the Quarto site, a browser for the examples with a way to visualize the
   mappings — both a cross-example overview and per-example detail.

## Non-goals / scope boundaries (YAGNI)

- **Generator fixes are in scope.** When a schema exposes a real shortcoming in
  `gen_data_dict.py` — a crash, a wrong mapping, an avoidable loss — fix it, with
  a regression test and the otters example kept passing. What stays *out* of
  scope is speculative rework not driven by an observed failure (YAGNI): we don't
  redesign the generator ahead of evidence, but every genuine gap the sweep
  surfaces is a candidate to fix within this project, and the findings record
  what was fixed versus what was left as an inherent format limitation.
- **No Parquet / data-level validation** for registry schemas — there is no data
  for them, so only `validate-spec` (schema-only) applies. `validate-meta` and
  `validate-data` remain exercised solely by the otters example.
- **The site is static.** Pages are generated from committed artifacts; nothing
  renders live. This keeps the GitHub Pages build engine-free (pure markdown +
  mermaid), matching the current `publish.yml` workflow.
- No round-tripping. As already documented, the conversion is one-way.

## Directory layout

```
examples/
  manifest.yaml              # source of truth: which schemas, from where
  <example-name>/
    src/                     # vendored LinkML input (full import closure, pinned)
      <schema>.yaml
      <imported-module>.yaml
    data-dict.yaml           # generator output (portable; no --emit-source)
    loss.log                 # generator stderr lossiness log
    report.json              # structured result (schema below)
run_examples.py              # harness: vendor + generate + validate-spec + report
build_site_pages.py          # reports -> committed site .qmd (matrix + per-example)
site/
  examples.qmd               # cross-example matrix (generated)
  examples/<name>.qmd        # per-example deep dive (generated)
```

Vendored inputs, generated outputs, `report.json`, and generated `.qmd` files
are all committed.

## `examples/manifest.yaml`

The only file edited by hand to add, remove, or repin an example. One entry per
example:

```yaml
- name: nmdc-schema
  domain: Microbiome / environmental genomics
  source_url: https://raw.githubusercontent.com/microbiomedata/nmdc-schema/<sha>/src/schema/nmdc.yaml
  ref: <git-sha-or-tag>          # pin, for reproducibility
  entrypoint: nmdc.yaml          # vendored file fed to the generator
  notes: "imports several modules; large"
```

## `run_examples.py` (harness)

PEP 723 inline metadata, run with `uv` (matching `gen_data_dict.py` and
`make_fixtures.py`). Depends on `linkml-runtime`, `pyyaml`, `requests` (or
`httpx`).

Two modes:

- **`--fetch`** — the only step that touches the network. For each manifest
  entry: download the entrypoint, parse its `imports:`, recursively fetch the
  import closure (skipping the built-in `linkml:*` imports, which
  `linkml-runtime` supplies), and vendor every file into `examples/<name>/src/`.
  Rewrites nothing except placement; `imports:` paths must still resolve locally
  (LinkML resolves relative imports from the schema's directory).
- **default (offline)** — for each entry:
  1. run `gen_data_dict.py src/<entrypoint>` → `data-dict.yaml` (+ capture stderr
     to `loss.log`);
  2. run `data-dict validate-spec data-dict.yaml`;
  3. write `report.json`.

  A schema that fails to load, generate, or validate does **not** abort the run.
  The harness records the failure in that example's `report.json` and continues.
  A run summary (counts of ok / holes / failed) is printed at the end.

## `report.json` (per example)

```json
{
  "name": "...", "domain": "...", "source_url": "...", "ref": "...",
  "load":     { "ok": true, "error": null },
  "generate": { "ok": true, "error": null },
  "counts":   { "classes": 0, "tables": 0, "enums": 0, "columns": 0,
                "relationships": 0, "scaffold_holes": 0 },
  "constructs": {
    "inheritance":    "flattened",
    "enums":          "clean",
    "units":          "clean",
    "foreign_keys":   "clean",
    "bounds":         "hole",
    "examples":       "hole",
    "uris":           "dropped",
    "nested_objects": "fk-coerced"
  },
  "validate_spec": { "ok": false, "output": "error[S07]: ..." }
}
```

`constructs` values come from a small controlled vocabulary so the matrix cells
stay consistent and color-codable:

| Value | Meaning |
|-------|---------|
| `clean` | construct present and carried across intact |
| `flattened` | inheritance collapsed into concrete tables |
| `dropped` | present in LinkML, no data-dict home (URIs, mappings) |
| `hole` | column needs a representation the schema didn't supply (`SCAFFOLD`) |
| `fk-coerced` | a class-valued slot forced into an FK column (may be wrong for inlined/nested objects) |
| `failed` | construct caused a load/generate/validate error |
| `n/a` | construct not present in this schema |

The harness derives these from the generator's loss log, the emitted
`data-dict.yaml`, and `SchemaView` introspection of the source.

## Site pages (`build_site_pages.py` → committed `.qmd`)

Reads every `report.json` and writes committed `.qmd` files. No Quarto engine
required.

- **`site/examples.qmd`** — the cross-example matrix. Rows = examples (name +
  domain + `validate-spec` ✅/❌); columns = the constructs above; cells = the
  controlled-vocab outcome as a colored badge. Each row links to its deep-dive
  page. Includes a generated legend.
- **`site/examples/<name>.qmd`** — per example: header (domain, source link,
  pinned `ref`, `validate-spec` verdict); the counts; **excerpted** LinkML source
  and generated data-dict side by side (excerpted because some schemas are
  thousands of lines — show representative slices and link to the full vendored
  files); the `loss.log`; and a per-schema construct mapping table.
- Navbar (`site/_quarto.yml`) gets an **Examples** entry pointing at
  `examples.qmd`.

## Candidate schemas (~12; final list verified during implementation)

Spanning domains, deliberately mixing clean and gnarly. Two are the
user-requested additions from outside the biomedical cluster:

| Name | Domain |
|------|--------|
| `ukgov-metadata-exchange-model` | UK government data-asset metadata (public sector) — LinkML in `src/model` |
| `infdb-metadata` (tum-ens/InfDB) | Relational database metadata: Database → Schema → Table → Column (energy infrastructure origin) |
| `nmdc-schema` | Microbiome / environmental genomics |
| `mixs` | Sequence / sample metadata standard |
| `biolink-model` | Biomedical upper ontology (inheritance stress case) |
| `sssom` | Ontology mapping standard |
| `environmental-data` (BASIN3D) | Water / environmental monitoring |
| `CoreMS` | Mass spectrometry |
| `ghga-metadata-schema` | Human genome-phenome archive metadata |
| `ccdhmodel` | Cancer data harmonization |
| `biotic-interactions` | Ecology / species interactions |
| `kgx` | Knowledge graph exchange |

The final set adjusts as schemas fail to fetch or resolve imports — those
failures are kept and reported, not swapped out silently. Target: ≥10 that load;
the request's minimum is 10 conversions.

## Findings write-up

A new section on `site/findings.qmd` (and a short pointer in `README.md`)
summarizes what the sweep revealed: which constructs survive cleanly across real
schemas (the showcase side), the shortcomings it exposed and which of those were
**fixed in the generator** versus left as inherent data-dict format limitations,
and the common reasons `validate-spec` still fails (unfilled `examples`/`range`
holes, dynamic/empty enums, and any remaining construct gaps). The existing
otters pages are unchanged and continue to pass.

## Verification

- `run_examples.py` (offline mode) runs clean against the vendored inputs and
  regenerates every `report.json`, `data-dict.yaml`, and `loss.log`
  deterministically.
- `build_site_pages.py` regenerates `site/examples.qmd` and each
  `site/examples/<name>.qmd` from the reports with no manual edits.
- `quarto render site` succeeds with the new pages and no engine dependency.
- At least 10 examples successfully produce a `data-dict.yaml`; the matrix
  honestly reflects each one's `validate-spec` verdict.
- Any generator fix made in response to a finding ships with a regression test,
  and the otters example (`validate-spec`/`-meta`/`-data`) still passes.
