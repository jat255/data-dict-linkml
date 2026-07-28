# Registry Schema Examples Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run `gen_data_dict.py` against ~12 real LinkML schemas from public sources, fix the generator shortcomings the sweep exposes, and publish a browsable Quarto view (cross-example matrix + per-example deep dives) of how each converts.

**Architecture:** A hand-authored `examples/manifest.yaml` names each schema and its pinned source. `run_examples.py --fetch` vendors each schema's full import closure into `examples/<name>/src/`; the default (offline) mode runs the generator + `data-dict validate-spec` over the vendored inputs and writes a structured `report.json` per example. `build_site_pages.py` turns those reports into committed `.qmd` pages, so the GitHub Pages build stays engine-free. Findings drive real generator fixes, each landing with a regression test that keeps the otters example passing.

**Tech Stack:** Python 3.10+ run via `uv` (PEP 723 inline metadata), `linkml-runtime` (`SchemaView`), `pyyaml`, `requests`; `pytest` for tests; the `data-dict` Rust CLI (0.0.1) at `~/.cargo/bin/data-dict`; Quarto for the site.

## Global Constraints

- Python scripts use PEP 723 inline metadata and run under `uv` (`#!/usr/bin/env -S uv run --script`); never `pip` into system Python.
- `requires-python = ">=3.10"` on every script.
- Generated data-dict files target data-dict spec `$version: 0.1.0`; built against data-dict CLI `0.0.1`, commit `c146baec42fceb360252d7670663bddb1f6dcfc7`.
- The `data-dict` binary lives at `~/.cargo/bin/data-dict` (not on PATH in non-login shells); reference it by expanded absolute path.
- Only `validate-spec` applies to registry schemas (no Parquet data); `validate-meta`/`-data` stay exercised solely by otters.
- No `Co-Authored-By` trailers; no Claude Code attribution in commits.
- Work happens on the `registry-examples` branch.
- Generated `.qmd`, vendored `src/`, `data-dict.yaml`, `loss.log`, and `report.json` are all committed artifacts.
- Run tests with: `uv run --with pytest --with linkml-runtime --with pyyaml --with requests pytest tests/ -v` (from repo root).

---

### Task 1: Test scaffolding + otters regression baseline

Establishes pytest and a safety-net test that pins current generator behavior before any generator change.

**Files:**
- Create: `tests/__init__.py` (empty)
- Create: `tests/conftest.py`
- Create: `tests/test_generator.py`

**Interfaces:**
- Consumes: `gen_data_dict.generate(schema_path: str, emit_source: bool = False) -> str` and module global `gen_data_dict.LOSS: list[str]` (already exist).
- Produces: `tests/conftest.py::data_dict_bin() -> str` (fixture returning the expanded `~/.cargo/bin/data-dict` path); `tests/conftest.py::run_validate_spec(dd_yaml_text: str, data_dict_bin: str) -> tuple[bool, str]` helper (writes YAML to a temp file, runs `validate-spec`, returns `(ok, combined_output)`).

- [ ] **Step 1: Write conftest with the CLI fixture and validate-spec helper**

```python
# tests/conftest.py
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def data_dict_bin() -> str:
    path = Path(os.path.expanduser("~/.cargo/bin/data-dict"))
    if not path.exists():
        pytest.skip("data-dict CLI not installed at ~/.cargo/bin/data-dict")
    return str(path)


def run_validate_spec(dd_yaml_text: str, data_dict_bin: str) -> tuple[bool, str]:
    """Write the YAML to a temp file and run `data-dict validate-spec` on it."""
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
        fh.write(dd_yaml_text)
        tmp = fh.name
    try:
        proc = subprocess.run(
            [data_dict_bin, "validate-spec", tmp],
            capture_output=True, text=True,
        )
        return proc.returncode == 0, proc.stdout + proc.stderr
    finally:
        os.unlink(tmp)
```

- [ ] **Step 2: Write `tests/__init__.py` (empty) and the failing otters baseline test**

```python
# tests/test_generator.py
import gen_data_dict
from tests.conftest import REPO_ROOT, run_validate_spec


def test_otters_generates_valid_spec(data_dict_bin):
    gen_data_dict.LOSS.clear()
    out = gen_data_dict.generate(str(REPO_ROOT / "otters.linkml.yaml"))
    assert "name: Otter" in out
    assert "name: Territory" in out
    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output
```

- [ ] **Step 3: Run the test to verify it passes (baseline is green)**

Run: `uv run --with pytest --with linkml-runtime --with pyyaml --with requests pytest tests/test_generator.py -v`
Expected: PASS (otters already converts cleanly; this pins that).

- [ ] **Step 4: Commit**

```bash
git add tests/__init__.py tests/conftest.py tests/test_generator.py
git commit -m "test: pin otters generator baseline as regression safety net"
```

---

### Task 2: Manifest + import-closure vendoring (`run_examples.py --fetch`)

Adds the manifest and the fetch path that vendors each schema's import closure. The import-parsing helper is pure and unit-tested; the network fetch is driven by it.

**Files:**
- Create: `examples/manifest.yaml`
- Create: `run_examples.py`
- Test: `tests/test_harness.py`

**Interfaces:**
- Produces:
  - `run_examples.load_manifest(path: str) -> list[dict]`
  - `run_examples.local_imports(schema_dict: dict) -> list[str]` — the schema's `imports` minus any `linkml:*` builtins (which `linkml-runtime` supplies).
  - `run_examples.raw_github_url(source_url: str, rel_import: str) -> str` — resolve a relative import against the entrypoint's raw URL.
  - `run_examples.fetch_closure(entry: dict, dest: Path, session) -> list[str]` — download entrypoint + closure into `dest`, return vendored filenames.
- Consumes (Task 3): the vendored `examples/<name>/src/<entrypoint>` files.

- [ ] **Step 1: Write the failing unit test for `local_imports` and `raw_github_url`**

```python
# tests/test_harness.py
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run --with pytest --with pyyaml --with requests pytest tests/test_harness.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'run_examples'` (or `AttributeError`).

- [ ] **Step 3: Create `run_examples.py` with the PEP 723 header and the fetch machinery**

```python
#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "linkml-runtime",
#     "pyyaml",
#     "requests",
# ]
# ///
"""run_examples: fetch, convert, and report on registry LinkML schemas.

Modes:
    run_examples.py --fetch        # vendor each schema's import closure (network)
    run_examples.py                # offline: generate + validate-spec + report.json
"""
from __future__ import annotations

import argparse
import posixpath
import sys
from pathlib import Path
from urllib.parse import urljoin

import yaml

REPO_ROOT = Path(__file__).resolve().parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def load_manifest(path: str) -> list[dict]:
    with open(path) as fh:
        return yaml.safe_load(fh)


def local_imports(schema_dict: dict) -> list[str]:
    """Imports declared by a schema, minus the built-in linkml:* modules."""
    return [
        imp for imp in (schema_dict.get("imports") or [])
        if not str(imp).startswith("linkml:")
    ]


def raw_github_url(source_url: str, rel_import: str) -> str:
    """Resolve a relative LinkML import against the entrypoint's raw URL.

    LinkML imports are extensionless and directory-relative; append .yaml.
    """
    base_dir = source_url.rsplit("/", 1)[0] + "/"
    resolved = urljoin(base_dir, rel_import)
    return posixpath.normpath(resolved).replace("https:/", "https://") + ".yaml"


def fetch_closure(entry: dict, dest: Path, session) -> list[str]:
    """Download the entrypoint and its transitive local imports into dest/."""
    dest.mkdir(parents=True, exist_ok=True)
    seen: dict[str, str] = {}  # url -> filename
    queue = [(entry["source_url"], entry["entrypoint"])]
    while queue:
        url, fname = queue.pop()
        if url in seen:
            continue
        resp = session.get(url, timeout=60)
        resp.raise_for_status()
        (dest / fname).write_text(resp.text)
        seen[url] = fname
        schema = yaml.safe_load(resp.text) or {}
        for imp in local_imports(schema):
            imp_url = raw_github_url(url, imp)
            imp_fname = imp_url.rsplit("/", 1)[-1]
            queue.append((imp_url, imp_fname))
    return sorted(seen.values())


def cmd_fetch() -> None:
    import requests
    session = requests.Session()
    for entry in load_manifest(str(EXAMPLES_DIR / "manifest.yaml")):
        dest = EXAMPLES_DIR / entry["name"] / "src"
        print(f"[fetch] {entry['name']} -> {dest}", file=sys.stderr)
        try:
            files = fetch_closure(entry, dest, session)
            print(f"        vendored {len(files)} file(s): {files}", file=sys.stderr)
        except Exception as exc:  # keep going; failures are data
            print(f"        FAILED: {exc}", file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fetch", action="store_true",
                    help="Vendor each manifest schema's import closure (network).")
    args = ap.parse_args()
    if args.fetch:
        cmd_fetch()
    else:
        raise SystemExit("offline mode is added in Task 3")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run to verify the unit tests pass**

Run: `uv run --with pytest --with linkml-runtime --with pyyaml --with requests pytest tests/test_harness.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Author `examples/manifest.yaml`**

Fill in the pinned raw-URL and entrypoint for each schema. Resolve each `source_url`/`ref` by checking the repo (`gh api repos/<org>/<repo>/commits` for a recent SHA, and the schema path). Start with these; the two user-requested non-biomedical schemas are required, the rest target domain spread:

```yaml
# examples/manifest.yaml — one entry per example. `ref` pins a commit SHA.
- name: ukgov-metadata-exchange-model
  domain: UK government data-asset metadata (public sector)
  source_url: https://raw.githubusercontent.com/co-cddo/ukgov-metadata-exchange-model/<sha>/src/model/<entrypoint>.yaml
  ref: <sha>
  entrypoint: <entrypoint>.yaml
  notes: "public-sector metadata; modular"
- name: infdb-metadata
  domain: Relational database metadata (energy infrastructure)
  source_url: https://raw.githubusercontent.com/tum-ens/InfDB/<sha>/tools/infdb-metadata/src/schema.yaml
  ref: <sha>
  entrypoint: schema.yaml
  notes: "Database -> Schema -> Table -> Column; small but non-trivial"
- name: nmdc-schema
  domain: Microbiome / environmental genomics
  source_url: https://raw.githubusercontent.com/microbiomedata/nmdc-schema/<sha>/src/schema/nmdc.yaml
  ref: <sha>
  entrypoint: nmdc.yaml
  notes: "large; multi-module"
- name: mixs
  domain: Sequence / sample metadata standard
  source_url: https://raw.githubusercontent.com/GenomicsStandardsConsortium/mixs/<sha>/src/mixs/schema/mixs.yaml
  ref: <sha>
  entrypoint: mixs.yaml
- name: biolink-model
  domain: Biomedical upper ontology (inheritance stress case)
  source_url: https://raw.githubusercontent.com/biolink/biolink-model/<sha>/src/biolink_model/schema/biolink_model.yaml
  ref: <sha>
  entrypoint: biolink_model.yaml
- name: sssom
  domain: Ontology mapping standard
  source_url: https://raw.githubusercontent.com/mapping-commons/sssom/<sha>/src/sssom_schema/schema/sssom_schema.yaml
  ref: <sha>
  entrypoint: sssom_schema.yaml
- name: ccdhmodel
  domain: Cancer data harmonization
  source_url: https://raw.githubusercontent.com/CBIIT/ccdhmodel/<sha>/src/linkml/<entrypoint>.yaml
  ref: <sha>
  entrypoint: <entrypoint>.yaml
- name: ghga-metadata-schema
  domain: Human genome-phenome archive metadata
  source_url: https://raw.githubusercontent.com/ghga-de/ghga-metadata-schema/<sha>/src/schema/<entrypoint>.yaml
  ref: <sha>
  entrypoint: <entrypoint>.yaml
- name: biotic-interactions
  domain: Ecology / species interactions
  source_url: https://raw.githubusercontent.com/<org>/<repo>/<sha>/<path>.yaml
  ref: <sha>
  entrypoint: <entrypoint>.yaml
- name: kgx
  domain: Knowledge graph exchange
  source_url: https://raw.githubusercontent.com/biolink/kgx/<sha>/<path>.yaml
  ref: <sha>
  entrypoint: <entrypoint>.yaml
- name: environmental-data
  domain: Water / environmental monitoring (BASIN3D)
  source_url: https://raw.githubusercontent.com/<org>/<repo>/<sha>/<path>.yaml
  ref: <sha>
  entrypoint: <entrypoint>.yaml
- name: coreMS
  domain: Mass spectrometry
  source_url: https://raw.githubusercontent.com/<org>/<repo>/<sha>/<path>.yaml
  ref: <sha>
  entrypoint: <entrypoint>.yaml
```

For each entry: verify the raw URL returns 200 (`curl -sI <url>`), replace every `<...>` placeholder with the real SHA/path, and drop any schema that cannot be located after a reasonable look — record it in Task 5's notes as "could not vendor" rather than leaving a placeholder. Keep at least 10 resolvable entries including the two required ones.

- [ ] **Step 6: Run the fetch and vendor the closures**

Run: `uv run run_examples.py --fetch`
Expected: per-example `[fetch]` lines; `examples/<name>/src/` populated. Some may print `FAILED` — that is acceptable and captured later.

- [ ] **Step 7: Commit the manifest, harness, and vendored inputs**

```bash
git add run_examples.py examples/manifest.yaml examples/*/src tests/test_harness.py
git commit -m "feat: add manifest and import-closure vendoring for registry examples"
```

---

### Task 3: Offline sweep — `report.json` with construct classifier

Adds the default (offline) mode: for each vendored example, load with `SchemaView`, run the generator, run `validate-spec`, classify constructs, and write `report.json`.

**Files:**
- Modify: `run_examples.py` (add offline mode + helpers)
- Test: `tests/test_harness.py` (add classifier test against otters)

**Interfaces:**
- Consumes: `gen_data_dict.generate`, `gen_data_dict.LOSS`; vendored `examples/<name>/src/<entrypoint>`.
- Produces:
  - `run_examples.classify_constructs(sv: SchemaView, dd_doc: dict, loss_lines: list[str]) -> dict[str, str]` — controlled-vocab per construct.
  - `run_examples.build_report(entry: dict, src_path: Path, data_dict_bin: str) -> dict` — the full `report.json` object.
  - `report.json` files at `examples/<name>/report.json`, plus `data-dict.yaml` and `loss.log`.

- [ ] **Step 1: Write the failing classifier test (using the real otters schema)**

```python
# add to tests/test_harness.py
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run --with pytest --with linkml-runtime --with pyyaml --with requests pytest tests/test_harness.py::test_classify_constructs_on_otters -v`
Expected: FAIL with `AttributeError: module 'run_examples' has no attribute 'classify_constructs'`.

- [ ] **Step 3: Add the classifier, report builder, and offline mode to `run_examples.py`**

Add these imports near the top: `import json`, `import subprocess`, `import os`, `from linkml_runtime import SchemaView`, and `import gen_data_dict`. Then add:

```python
def _columns(dd_doc: dict) -> list[dict]:
    return [c for t in dd_doc.get("tables", []) for c in t.get("columns", [])]


def classify_constructs(sv, dd_doc: dict, loss_lines: list[str]) -> dict:
    loss = "\n".join(loss_lines)
    cols = _columns(dd_doc)
    classes = list(sv.all_classes().values())
    out: dict[str, str] = {}

    if any(c.abstract or c.mixin or c.is_a or c.mixins for c in classes):
        out["inheritance"] = "flattened"
    else:
        out["inheritance"] = "n/a"

    enum_cols = [c for c in cols if c.get("type") == "enum"]
    if not enum_cols:
        out["enums"] = "n/a"
    elif any(not c.get("values") for c in enum_cols):
        out["enums"] = "hole"
    else:
        out["enums"] = "clean"

    out["units"] = "clean" if any("units" in c for c in cols) else "n/a"
    out["foreign_keys"] = "clean" if dd_doc.get("relationships") else "n/a"

    # nested / inlined class-valued slots forced into FK id columns
    nested = False
    for cname in sv.all_classes():
        for s in sv.class_induced_slots(cname):
            if s.range in sv.all_classes() and (s.multivalued or s.inlined or s.inlined_as_list):
                nested = True
    out["nested_objects"] = "fk-coerced" if nested else "n/a"

    range_cols = [c for c in cols if "range" in c]
    if "range [min,max]" in loss:
        out["bounds"] = "hole"
    elif range_cols:
        out["bounds"] = "clean"
    else:
        out["bounds"] = "n/a"

    ex_cols = [c for c in cols if "examples" in c]
    if "non-empty examples" in loss:
        out["examples"] = "hole"
    elif any(c.get("examples") for c in ex_cols):
        out["examples"] = "clean"
    else:
        out["examples"] = "n/a"

    if sv.schema.prefixes or any(getattr(c, "class_uri", None) for c in classes):
        out["uris"] = "dropped"
    else:
        out["uris"] = "n/a"
    return out


def _data_dict_bin() -> str:
    return os.path.expanduser("~/.cargo/bin/data-dict")


def build_report(entry: dict, src_path: Path, data_dict_bin: str) -> dict:
    report = {
        "name": entry["name"], "domain": entry.get("domain", ""),
        "source_url": entry.get("source_url", ""), "ref": entry.get("ref", ""),
        "load": {"ok": False, "error": None},
        "generate": {"ok": False, "error": None},
        "counts": {}, "constructs": {},
        "validate_spec": {"ok": False, "output": ""},
    }
    out_dir = src_path.parent
    try:
        sv = SchemaView(str(src_path))
        sv.all_classes()  # force resolution of imports
        report["load"]["ok"] = True
    except Exception as exc:
        report["load"]["error"] = f"{type(exc).__name__}: {exc}"
        return report
    try:
        gen_data_dict.LOSS.clear()
        out = gen_data_dict.generate(str(src_path))
        loss_lines = list(gen_data_dict.LOSS)
        (out_dir / ".." / "data-dict.yaml").resolve().write_text(out)
        (out_dir / ".." / "loss.log").resolve().write_text("\n".join(loss_lines) + "\n")
        report["generate"]["ok"] = True
    except Exception as exc:
        report["generate"]["error"] = f"{type(exc).__name__}: {exc}"
        return report
    dd_doc = yaml.safe_load(out)
    report["counts"] = {
        "classes": len(sv.all_classes()),
        "tables": len(dd_doc.get("tables", [])),
        "enums": len(sv.all_enums()),
        "columns": len(_columns(dd_doc)),
        "relationships": len(dd_doc.get("relationships", [])),
        "scaffold_holes": sum("INCOMPLETE SCHEMA" in ln for ln in loss_lines),
    }
    report["constructs"] = classify_constructs(sv, dd_doc, loss_lines)
    proc = subprocess.run(
        [data_dict_bin, "validate-spec", str((out_dir / ".." / "data-dict.yaml").resolve())],
        capture_output=True, text=True,
    )
    report["validate_spec"] = {"ok": proc.returncode == 0, "output": proc.stdout + proc.stderr}
    return report


def cmd_offline() -> None:
    data_dict_bin = _data_dict_bin()
    ok = holes = failed = 0
    for entry in load_manifest(str(EXAMPLES_DIR / "manifest.yaml")):
        ex_dir = EXAMPLES_DIR / entry["name"]
        src_path = ex_dir / "src" / entry["entrypoint"]
        if not src_path.exists():
            print(f"[skip] {entry['name']}: no vendored src", file=sys.stderr)
            continue
        report = build_report(entry, src_path, data_dict_bin)
        (ex_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        if not report["generate"]["ok"]:
            failed += 1
            state = "FAILED"
        elif report["validate_spec"]["ok"]:
            ok += 1
            state = "ok"
        else:
            holes += 1
            state = "spec-invalid"
        print(f"[report] {entry['name']}: {state}", file=sys.stderr)
    print(f"\nSummary: {ok} ok, {holes} spec-invalid, {failed} failed", file=sys.stderr)
```

Then change `main()` so the `else` branch calls `cmd_offline()` instead of raising.

- [ ] **Step 4: Run to verify the classifier test passes**

Run: `uv run --with pytest --with linkml-runtime --with pyyaml --with requests pytest tests/test_harness.py -v`
Expected: PASS (all harness tests, including the otters classifier).

- [ ] **Step 5: Commit**

```bash
git add run_examples.py tests/test_harness.py
git commit -m "feat: offline sweep with report.json and construct classifier"
```

---

### Task 4: Site page generation (`build_site_pages.py`)

Turns the `report.json` files into committed `.qmd` — the cross-example matrix and one deep-dive per example — and adds the navbar entry. No Quarto engine required.

**Files:**
- Create: `build_site_pages.py`
- Create (generated, committed): `site/examples.qmd`, `site/examples/<name>.qmd`
- Modify: `site/_quarto.yml` (navbar)
- Test: `tests/test_site_pages.py`

**Interfaces:**
- Consumes: `examples/<name>/report.json`, `examples/<name>/data-dict.yaml`, `examples/<name>/loss.log`, `examples/<name>/src/<entrypoint>`.
- Produces:
  - `build_site_pages.badge(value: str) -> str` — controlled-vocab value → a Quarto `[text]{.badge}`-style span with a CSS class.
  - `build_site_pages.matrix_page(reports: list[dict]) -> str` — full `examples.qmd` text.
  - `build_site_pages.example_page(report: dict, src_excerpt: str, dd_text: str, loss: str) -> str` — one deep-dive `.qmd` text.

- [ ] **Step 1: Write the failing test for `badge` and `matrix_page`**

```python
# tests/test_site_pages.py
import build_site_pages


def test_badge_maps_vocab_to_span():
    assert "clean" in build_site_pages.badge("clean")
    assert "{.dd-clean}" in build_site_pages.badge("clean")
    assert "{.dd-hole}" in build_site_pages.badge("hole")


def test_matrix_page_has_row_per_report_and_links():
    reports = [
        {"name": "alpha", "domain": "D1",
         "validate_spec": {"ok": True}, "generate": {"ok": True},
         "constructs": {"inheritance": "flattened", "enums": "clean", "units": "n/a",
                        "foreign_keys": "clean", "bounds": "hole", "examples": "clean",
                        "uris": "dropped", "nested_objects": "n/a"}},
        {"name": "beta", "domain": "D2",
         "validate_spec": {"ok": False}, "generate": {"ok": False},
         "constructs": {}},
    ]
    page = build_site_pages.matrix_page(reports)
    assert "examples/alpha.qmd" in page
    assert "examples/beta.qmd" in page
    assert "D1" in page and "D2" in page
    assert page.startswith("---")  # YAML front matter
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run --with pytest --with pyyaml pytest tests/test_site_pages.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'build_site_pages'`.

- [ ] **Step 3: Write `build_site_pages.py`**

```python
#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pyyaml",
# ]
# ///
"""build_site_pages: turn examples/*/report.json into committed Quarto pages."""
from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
EXAMPLES_DIR = REPO_ROOT / "examples"
SITE_DIR = REPO_ROOT / "site"

CONSTRUCT_COLS = [
    "inheritance", "enums", "units", "foreign_keys",
    "bounds", "examples", "uris", "nested_objects",
]
LEGEND = {
    "clean": "carried across intact",
    "flattened": "inheritance collapsed into concrete tables",
    "dropped": "no data-dict home (URIs/mappings)",
    "hole": "needs a representation the schema didn't supply",
    "fk-coerced": "class-valued slot forced into an FK id column",
    "failed": "caused a load/generate/validate error",
    "n/a": "not present in this schema",
}


def badge(value: str) -> str:
    slug = value.replace("/", "").replace("-", "")  # fk-coerced -> fkcoerced, n/a -> na
    return f"[{value}]{{.dd-{slug}}}"


def _load_reports() -> list[dict]:
    reports = []
    for rj in sorted(EXAMPLES_DIR.glob("*/report.json")):
        reports.append(json.loads(rj.read_text()))
    return reports


def matrix_page(reports: list[dict]) -> str:
    lines = ["---", 'title: "Examples"', "---", "",
             "Each row is a real LinkML schema run through `gen_data_dict.py`. "
             "The final column is the `validate-spec` verdict on the generated "
             "`data-dict.yaml`.", ""]
    header = "| Example | Domain | " + " | ".join(CONSTRUCT_COLS) + " | spec |"
    sep = "|" + "---|" * (len(CONSTRUCT_COLS) + 3)
    lines += [header, sep]
    for r in reports:
        verdict = "✅" if r.get("validate_spec", {}).get("ok") else "❌"
        cells = [badge(r.get("constructs", {}).get(c, "failed")) for c in CONSTRUCT_COLS]
        link = f"[{r['name']}](examples/{r['name']}.qmd)"
        lines.append(f"| {link} | {r.get('domain','')} | " + " | ".join(cells) + f" | {verdict} |")
    lines += ["", "## Legend", ""]
    for k, v in LEGEND.items():
        lines.append(f"- {badge(k)} — {v}")
    return "\n".join(lines) + "\n"


def example_page(report: dict, src_excerpt: str, dd_text: str, loss: str) -> str:
    name = report["name"]
    verdict = "✅ ok" if report.get("validate_spec", {}).get("ok") else "❌ spec-invalid"
    counts = report.get("counts", {})
    counts_line = ", ".join(f"{k}: {v}" for k, v in counts.items()) or "—"
    err = report.get("generate", {}).get("error") or report.get("load", {}).get("error")
    parts = [
        "---", f'title: "{name}"', "---", "",
        f"**Domain:** {report.get('domain','')}  ",
        f"**Source:** <{report.get('source_url','')}> (pinned `{report.get('ref','')}`)  ",
        f"**validate-spec:** {verdict}", "",
        f"**Counts:** {counts_line}", "",
    ]
    if err:
        parts += ["::: {.callout-warning}", f"Load/generate error: `{err}`", ":::", ""]
    parts += [
        "## LinkML source (excerpt)", "", "```yaml", src_excerpt.rstrip(), "```", "",
        "## Generated data-dict (excerpt)", "", "```yaml", dd_text.rstrip(), "```", "",
        "## Lossiness log", "", "```", loss.rstrip() or "(none)", "```", "",
    ]
    vs = report.get("validate_spec", {}).get("output", "").strip()
    if vs:
        parts += ["## validate-spec output", "", "```", vs, "```", ""]
    return "\n".join(parts) + "\n"


def _excerpt(text: str, max_lines: int = 60) -> str:
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    return "\n".join(lines[:max_lines]) + f"\n# ... ({len(lines) - max_lines} more lines; see the vendored file)"


def main() -> None:
    (SITE_DIR / "examples").mkdir(parents=True, exist_ok=True)
    reports = _load_reports()
    (SITE_DIR / "examples.qmd").write_text(matrix_page(reports))
    for r in reports:
        ex = EXAMPLES_DIR / r["name"]
        entry_src = next((ex / "src").glob("*.yaml"), None)
        src_excerpt = _excerpt(entry_src.read_text()) if entry_src else "(no vendored source)"
        dd = ex / "data-dict.yaml"
        dd_text = _excerpt(dd.read_text()) if dd.exists() else "(not generated)"
        loss = (ex / "loss.log").read_text() if (ex / "loss.log").exists() else ""
        (SITE_DIR / "examples" / f"{r['name']}.qmd").write_text(
            example_page(r, src_excerpt, dd_text, loss)
        )
    print(f"Wrote examples.qmd + {len(reports)} example page(s)")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run to verify the tests pass**

Run: `uv run --with pytest --with pyyaml pytest tests/test_site_pages.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Add the navbar entry and badge CSS to `site/_quarto.yml`**

In `_quarto.yml`, add an Examples link after the Overview entry in `navbar.left`:

```yaml
      - href: examples.qmd
        text: Examples
```

And add minimal badge styling under `format.html` so the vocab spans render as colored chips:

```yaml
    css: styles.css
```

Create `site/styles.css`:

```css
.dd-clean      { background:#e8f5e9; color:#1b5e20; padding:0 .35em; border-radius:.3em; }
.dd-flattened  { background:#fff3e0; color:#e65100; padding:0 .35em; border-radius:.3em; }
.dd-dropped    { background:#eceff1; color:#37474f; padding:0 .35em; border-radius:.3em; }
.dd-hole       { background:#fff8e1; color:#f57f17; padding:0 .35em; border-radius:.3em; }
.dd-fkcoerced  { background:#f3e5f5; color:#6a1b9a; padding:0 .35em; border-radius:.3em; }
.dd-failed     { background:#ffebee; color:#b71c1c; padding:0 .35em; border-radius:.3em; }
.dd-na         { background:#f5f5f5; color:#9e9e9e; padding:0 .35em; border-radius:.3em; }
```

- [ ] **Step 6: Generate the pages from the current reports**

Run: `uv run build_site_pages.py`
Expected: `Wrote examples.qmd + N example page(s)`.

- [ ] **Step 7: Commit**

```bash
git add build_site_pages.py site/examples.qmd site/examples site/_quarto.yml site/styles.css tests/test_site_pages.py
git commit -m "feat: generate example matrix and per-example Quarto pages"
```

---

### Task 5: Run the real sweep and triage findings

Runs the full offline sweep over the vendored inputs and records what broke, as the input to Task 6's fixes.

**Files:**
- Create: `examples/SWEEP_NOTES.md`
- Update (generated): `examples/*/report.json`, `data-dict.yaml`, `loss.log`

- [ ] **Step 1: Run the offline sweep**

Run: `uv run run_examples.py`
Expected: a `[report] <name>: ...` line per example and a final `Summary: X ok, Y spec-invalid, Z failed`.

- [ ] **Step 2: Triage into `examples/SWEEP_NOTES.md`**

For every example not `ok`, read its `report.json` (`load.error`, `generate.error`, `validate_spec.output`) and its `loss.log`, and write one entry:

```markdown
# Sweep triage — 2026-07-24

Summary: X ok, Y spec-invalid, Z failed (of N attempted).

## <name>
- Verdict: <failed | spec-invalid | ok>
- Symptom: <the exact error text or validate-spec code, e.g. `error[S07]: enum 'X' has empty values`>
- Root cause: <generator behavior vs inherent data-dict limitation>
- Action: <FIX in gen_data_dict.py (Task 6) | INHERENT LIMITATION (document only) | COULD NOT VENDOR>
```

Classify each as either a **generator fix** (crash, wrong mapping, avoidable loss) or an **inherent limitation** (data-dict genuinely can't express it — record for the findings page).

- [ ] **Step 3: Commit the sweep artifacts and triage**

```bash
git add examples/SWEEP_NOTES.md examples/*/report.json examples/*/data-dict.yaml examples/*/loss.log
git commit -m "chore: run registry sweep and triage findings"
```

---

### Task 6: Generator fix loop (per triaged finding)

For each finding marked **FIX** in `SWEEP_NOTES.md`, run this loop once. Below is a fully worked example for the most likely finding — an enum with no `permissible_values` (dynamic/reachable-from enums) currently emits an empty `values` list, which `validate-spec` rejects. Replicate the same test→fix→regenerate shape for every other FIX finding.

**Files:**
- Modify: `gen_data_dict.py`
- Test: `tests/test_generator.py`
- Regenerate: affected `examples/*/report.json`, `data-dict.yaml`, `loss.log`; `site/*`

**Interfaces:**
- Consumes/Produces: same `gen_data_dict.generate` signature; behavior change only.

- [ ] **Step 1: Add a fixture schema and a failing regression test for the finding**

```python
# add to tests/test_generator.py
import textwrap

def _write(tmp_path, text):
    p = tmp_path / "s.yaml"
    p.write_text(textwrap.dedent(text))
    return str(p)


def test_empty_enum_does_not_emit_empty_values(tmp_path, data_dict_bin):
    schema = """
    id: https://example.org/empty-enum
    name: empty_enum
    prefixes: {linkml: https://w3id.org/linkml/}
    default_range: string
    imports: [linkml:types]
    enums:
      OpenEnum:
        reachable_from:
          source_ontology: obo:go
    classes:
      Rec:
        attributes:
          id: {identifier: true, range: integer}
          kind: {range: OpenEnum, examples: [{value: "GO:0008150"}]}
    """
    gen_data_dict.LOSS.clear()
    out = gen_data_dict.generate(_write(tmp_path, schema))
    ok, output = run_validate_spec(out, data_dict_bin)
    assert ok, output
```

- [ ] **Step 2: Run to verify it fails**

Run: `uv run --with pytest --with linkml-runtime --with pyyaml --with requests pytest tests/test_generator.py::test_empty_enum_does_not_emit_empty_values -v`
Expected: FAIL — `validate-spec` rejects the empty `values: []` on the enum column.

- [ ] **Step 3: Fix the generator**

In `gen_data_dict.py`, in `build_column`, replace the enum branch so an enum with no permissible values degrades to a `string` column carrying the slot's examples (and log the loss), instead of emitting empty `values`:

```python
    if dd_type == "enum":
        pvs = sv.get_enum(rng).permissible_values
        if not pvs:
            note_loss(
                f"slot '{slot.name}': enum '{rng}' has no permissible_values "
                f"(dynamic/reachable_from); emitted as string"
            )
            col["type"] = "string"
            if not examples:
                note_loss(
                    f"INCOMPLETE SCHEMA: column '{cls_name}.{slot.name}' (string from "
                    f"open enum) needs non-empty examples; add `examples:` to the slot."
                )
            col["examples"] = examples
        elif any(pv.description or pv.title for pv in pvs.values()):
            col["values"] = OrderedDict(
                (k, pv.title or pv.description or k) for k, pv in pvs.items()
            )
        else:
            col["values"] = list(pvs.keys())
```

- [ ] **Step 4: Run the full generator test file (new test passes, otters baseline still green)**

Run: `uv run --with pytest --with linkml-runtime --with pyyaml --with requests pytest tests/test_generator.py -v`
Expected: PASS for both `test_otters_generates_valid_spec` and `test_empty_enum_does_not_emit_empty_values`.

- [ ] **Step 5: Regenerate sweep artifacts and site pages**

Run: `uv run run_examples.py && uv run build_site_pages.py`
Expected: the affected examples move from `spec-invalid`/`failed` toward `ok`; `Summary` improves.

- [ ] **Step 6: Commit**

```bash
git add gen_data_dict.py tests/test_generator.py examples site/examples.qmd site/examples
git commit -m "fix(generator): degrade open enums to string columns; regenerate examples"
```

- [ ] **Step 7: Repeat Steps 1–6 for each remaining FIX finding in SWEEP_NOTES.md**

Each iteration: a fixture-based regression test reproducing the finding, the minimal generator change, the otters baseline staying green, and a regenerate+commit. Stop when every FIX finding is resolved or reclassified as an inherent limitation in `SWEEP_NOTES.md`.

---

### Task 7: Findings write-up and final render

Summarizes the sweep on the site and README, and verifies the whole thing renders.

**Files:**
- Modify: `site/findings.qmd`
- Modify: `site/index.qmd` (replace the aspirational TODO with a link to Examples)
- Modify: `README.md` (replace its TODO; add an Examples pointer)

- [ ] **Step 1: Add a "Sweep across registry schemas" section to `site/findings.qmd`**

Write a section, driven by `SWEEP_NOTES.md` and the final `report.json` counts, covering: how many of the N schemas converted cleanly (the showcase), which constructs survived across domains, which generator shortcomings were **fixed** (link each to its commit/test), and which failures are inherent data-dict limitations. Include the final `Summary: X ok, Y spec-invalid, Z failed`.

- [ ] **Step 2: Replace the TODO in `site/index.qmd`**

Remove the `## TODO` block (lines with "Generalize this example beyond the otters schema…") and add, under "Where to go next", a bullet:

```markdown
- [Examples](examples.qmd) runs the generator across a dozen real registry
  schemas and shows how each converts.
```

- [ ] **Step 3: Replace the TODO in `README.md`**

Remove the root `## TODO` block and add a line under "Summary of findings" pointing at the rendered Examples page and `examples/` directory.

- [ ] **Step 4: Render the whole site and confirm it builds engine-free**

Run: `quarto render site`
Expected: builds `site/_site/` with `examples.html` and one page per example, no Python/R engine invoked, no errors.

- [ ] **Step 5: Run the full test suite**

Run: `uv run --with pytest --with linkml-runtime --with pyyaml --with requests pytest tests/ -v`
Expected: all tests PASS.

- [ ] **Step 6: Commit**

```bash
git add site/findings.qmd site/index.qmd README.md
git commit -m "docs: write up the registry sweep findings; link Examples page"
```

---

## Self-Review notes

- **Spec coverage:** ≥10 conversions across domains → Tasks 2/5 (manifest + sweep); examples directory → `examples/` (Tasks 2–3); site browser with matrix + per-example mapping → Task 4; showcase + hardening framing → Tasks 5–7; generator fixes in scope with regression tests → Task 6; findings write-up → Task 7; otters kept passing → Task 1 baseline + Task 6 Step 4.
- **`validate-spec`-only** for registry schemas is honored (Task 3); otters retains `-meta`/`-data` (unchanged).
- **Reproducibility:** vendored inputs + pinned `ref` (Task 2); offline mode is deterministic (Task 3).
- The single unavoidable non-determinism is which schemas resolve from the network at fetch time; Task 2 Step 5 requires ≥10 resolvable entries and records the rest as "could not vendor."
