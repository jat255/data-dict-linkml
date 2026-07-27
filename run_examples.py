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
import json
import os
import posixpath
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin

import yaml
from linkml_runtime import SchemaView

import gen_data_dict

REPO_ROOT = Path(__file__).resolve().parent
EXAMPLES_DIR = REPO_ROOT / "examples"

CONSTRUCT_KEYS = ["inheritance", "enums", "units", "foreign_keys",
                  "bounds", "examples", "uris", "nested_objects"]
COUNT_KEYS = ["classes", "tables", "enums", "columns", "relationships", "filled"]

# Loss-marker prefixes for honest fills (see gen_data_dict). Counted as `filled`
# and keyed on by classify_constructs. Grouped by which construct they fill so
# classify_constructs can key on the group directly instead of re-listing the
# same literal strings.
RANGE_FILL_MARKERS = ("UNBOUNDED RANGE", "PARTIAL RANGE")
EXAMPLE_FILL_MARKERS = ("NUMERIC NO EXAMPLES", "PLACEHOLDER EXAMPLES", "NO ID EXAMPLES")
FILL_MARKERS = RANGE_FILL_MARKERS + EXAMPLE_FILL_MARKERS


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
        (dest / fname).write_bytes(resp.content)
        seen[url] = fname
        schema = yaml.safe_load(resp.content) or {}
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

    all_classes = set(sv.all_classes())
    has_class_slot = any(
        s.range in all_classes
        for cname in sv.all_classes()
        for s in sv.class_induced_slots(cname)
    )
    dropped_ref = "relationship lost" in loss

    if dd_doc.get("relationships"):
        out["foreign_keys"] = "clean"
    elif has_class_slot:
        out["foreign_keys"] = "dropped"
    else:
        out["foreign_keys"] = "n/a"

    out["nested_objects"] = "dropped" if dropped_ref else "n/a"

    range_cols = [c for c in cols if "range" in c]
    if any(m in loss for m in RANGE_FILL_MARKERS):
        out["bounds"] = "filled"
    elif range_cols:
        out["bounds"] = "clean"
    else:
        out["bounds"] = "n/a"

    ex_cols = [c for c in cols if "examples" in c]
    if any(m in loss for m in EXAMPLE_FILL_MARKERS):
        out["examples"] = "filled"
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
        "counts": {k: 0 for k in COUNT_KEYS},
        "constructs": {k: "failed" for k in CONSTRUCT_KEYS},
        "validate_spec": {"ok": False, "output": ""},
    }
    out_dir = src_path.parent
    dd_path = (out_dir / ".." / "data-dict.yaml").resolve()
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
        dd_path.write_text(out)
        (out_dir / ".." / "loss.log").resolve().write_text("\n".join(loss_lines) + "\n")
        report["generate"]["ok"] = True
    except Exception as exc:
        report["generate"]["error"] = f"{type(exc).__name__}: {exc}"
        return report
    try:
        dd_doc = yaml.safe_load(out)
        report["counts"] = {
            "classes": len(sv.all_classes()),
            "tables": len(dd_doc.get("tables", [])),
            "enums": len(sv.all_enums()),
            "columns": len(_columns(dd_doc)),
            "relationships": len(dd_doc.get("relationships", [])),
            "filled": sum(
                any(m in ln for m in FILL_MARKERS) for ln in loss_lines
            ),
        }
        report["constructs"] = classify_constructs(sv, dd_doc, loss_lines)
        proc = subprocess.run(
            [data_dict_bin, "validate-spec", str(dd_path)],
            capture_output=True, text=True,
        )
        report["validate_spec"] = {"ok": proc.returncode == 0, "output": proc.stdout + proc.stderr}
    except Exception as exc:
        report["validate_spec"] = {"ok": False, "output": f"{type(exc).__name__}: {exc}"}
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
        try:
            report = build_report(entry, src_path, data_dict_bin)
        except Exception as exc:  # never let one bad schema abort the sweep
            report = {
                "name": entry["name"], "domain": entry.get("domain", ""),
                "source_url": entry.get("source_url", ""), "ref": entry.get("ref", ""),
                "load": {"ok": False, "error": f"{type(exc).__name__}: {exc}"},
                "generate": {"ok": False, "error": None},
                "counts": {k: 0 for k in COUNT_KEYS},
                "constructs": {k: "failed" for k in CONSTRUCT_KEYS},
                "validate_spec": {"ok": False, "output": ""},
            }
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fetch", action="store_true",
                    help="Vendor each manifest schema's import closure (network).")
    args = ap.parse_args()
    if args.fetch:
        cmd_fetch()
    else:
        cmd_offline()


if __name__ == "__main__":
    main()
