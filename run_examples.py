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
