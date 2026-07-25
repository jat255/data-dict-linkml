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
