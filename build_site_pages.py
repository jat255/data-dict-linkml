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
import re
from pathlib import Path

import yaml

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
    "dropped": "present in LinkML but no valid data-dict representation — "
               "omitted (URIs/mappings, or a class reference/relationship "
               "that can't be expressed as a foreign key)",
    "hole": "needs a representation the schema didn't supply",
    "filled": "no real value in the source — an unbounded range or a "
              "placeholder/re-typed column was emitted to stay valid without "
              "inventing data (see the loss log)",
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


def _load_manifest(examples_dir: Path = EXAMPLES_DIR) -> dict[str, str]:
    """name -> entrypoint filename, from examples/manifest.yaml."""
    manifest_path = examples_dir / "manifest.yaml"
    if not manifest_path.exists():
        return {}
    entries = yaml.safe_load(manifest_path.read_text()) or []
    return {e["name"]: e["entrypoint"] for e in entries if e.get("entrypoint")}


def source_excerpt_for(
    name: str,
    examples_dir: Path = EXAMPLES_DIR,
    manifest: dict[str, str] | None = None,
) -> str:
    """Pick the example's real LinkML entrypoint (per manifest) and excerpt it.

    Falls back to an arbitrary vendored *.yaml only if the manifest has no
    entry for this example, or the named entrypoint file is missing (e.g. a
    failed-to-vendor example) -- so page generation still degrades gracefully.
    """
    if manifest is None:
        manifest = _load_manifest(examples_dir)
    src_dir = examples_dir / name / "src"
    entry_src = None
    entrypoint = manifest.get(name)
    if entrypoint:
        candidate = src_dir / entrypoint
        if candidate.exists():
            entry_src = candidate
    if entry_src is None:
        entry_src = next(src_dir.glob("*.yaml"), None)
    if entry_src is None:
        return "(no vendored source)"
    return _excerpt(entry_src.read_text())


def matrix_page(reports: list[dict]) -> str:
    lines = ["---", 'title: "Examples"', "---", "",
             "Each row is a real LinkML schema run through `gen_data_dict.py`. "
             "The final **spec** column is data-dict's own verdict on the generated "
             "`data-dict.yaml`:", "",
             "- **✅ — data-dict's `validate-spec` accepted the generated "
             "`data-dict.yaml` as valid** (a structurally valid data-dict).",
             "- ❌ — `validate-spec` reported errors.", ""]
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


def _fence_for(content: str) -> str:
    """A backtick fence long enough to safely contain any ``` run in content.

    CommonMark allows fences of >=3 backticks as long as the fence itself is
    longer than any backtick run inside the fenced content, so this returns
    the shortest fence (min 3 backticks) that satisfies that.
    """
    longest_run = max((len(m) for m in re.findall(r"`+", content)), default=0)
    return "`" * max(3, longest_run + 1)


def _fenced_block(content: str, lang: str = "") -> list[str]:
    fence = _fence_for(content)
    return [f"{fence}{lang}", content.rstrip(), fence]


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
    parts += ["## LinkML source (excerpt)", ""] + _fenced_block(src_excerpt, "yaml") + [""]
    parts += ["## Generated data-dict (excerpt)", ""] + _fenced_block(dd_text, "yaml") + [""]
    parts += ["## Lossiness log", ""] + _fenced_block(loss.rstrip() or "(none)") + [""]
    vs = report.get("validate_spec", {}).get("output", "").strip()
    if vs:
        parts += ["## validate-spec output", ""] + _fenced_block(vs) + [""]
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
    manifest = _load_manifest(EXAMPLES_DIR)
    for r in reports:
        ex = EXAMPLES_DIR / r["name"]
        src_excerpt = source_excerpt_for(r["name"], EXAMPLES_DIR, manifest)
        dd = ex / "data-dict.yaml"
        dd_text = _excerpt(dd.read_text()) if dd.exists() else "(not generated)"
        loss = (ex / "loss.log").read_text() if (ex / "loss.log").exists() else ""
        (SITE_DIR / "examples" / f"{r['name']}.qmd").write_text(
            example_page(r, src_excerpt, dd_text, loss)
        )
    print(f"Wrote examples.qmd + {len(reports)} example page(s)")


if __name__ == "__main__":
    main()
