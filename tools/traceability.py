"""Check the plan's traceability and build the trace matrices.

Reads the needs, requirements, and risks in ``docs/PLAN.md``, the verification
matrix and validation studies in ``docs/VV_PLAN.md``, and the source coverage
in ``docs/SOURCE_REVIEW.md``. Writes ``docs/traceability.csv`` and
``docs/TRACE_MATRICES.md``. Standard library only.

Usage::

    python tools/traceability.py           # check, then regenerate both files
    python tools/traceability.py --check   # exit 1 on a gap or a stale file
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"
REQ = re.compile(r"^(AST|SCH|COL|ANA|CTL|DEV|SVC|STU|REC|SHR|REP|NFR)-\d{2}$")
METHODS = {"U", "I", "S", "V", "R"}
METHOD_NAMES = "U unit, I integration, S system, V validation, R review"


def rows(name: str, pattern: str, columns: int) -> list[list[str]]:
    """Return the table rows of a document whose first cell matches ``pattern``."""
    found = []
    for line in (DOCS / name).read_text("utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) == columns and re.match(pattern, cells[0]):
            found.append(cells)
    return found


def split(cell: str) -> list[str]:
    """Split a comma-separated cell."""
    return [part.strip() for part in cell.split(",") if part.strip()]


def keyed(table: list[list[str]], errors: list[str]) -> dict[str, list[str]]:
    """Index rows by ID, reporting duplicates."""
    out: dict[str, list[str]] = {}
    for first, *rest in table:
        if first in out:
            errors.append(f"{first}: defined twice")
        out[first] = rest
    return out


def load() -> tuple[dict[str, dict[str, list[str]]], list[str]]:
    """Read every table and return it with the list of trace errors."""
    errors: list[str] = []
    req_id = r"^[A-Z]{3}-\d{2}$"
    data = {
        "needs": keyed(rows("PLAN.md", r"^UN-\d{2}$", 3), errors),
        "reqs": keyed(rows("PLAN.md", req_id, 5), errors),
        "risks": keyed(rows("PLAN.md", r"^RK-\d{2}$", 5), errors),
        "studies": keyed(rows("VV_PLAN.md", r"^HV-\d{2}$", 6), errors),
        "sources": keyed(rows("SOURCE_REVIEW.md", r"^SRC-\d{2}$", 4), errors),
        "milestones": {
            c[0].strip("*").split()[0]: c[1:] for c in rows("PLAN.md", r"^\*\*M\d ", 4)
        },
        "verify": {},
    }
    for ids, methods, activities in rows("VV_PLAN.md", r"^[A-Z]{3}-\d{2}(, |$)", 3):
        for rid in split(ids):
            if rid in data["verify"]:
                errors.append(f"{rid}: listed twice in the verification matrix")
            data["verify"][rid] = [methods, activities]

    needs, reqs, studies = data["needs"], data["reqs"], data["studies"]
    for name in data:
        if not data[name]:
            errors.append(f"no {name} found: table layout changed?")
    for rid, (_, priority, milestone, need_ids) in reqs.items():
        if not REQ.match(rid):
            errors.append(f"{rid}: unknown requirement group")
        if priority not in {"M", "S", "C"}:
            errors.append(f"{rid}: priority {priority!r}")
        if milestone not in data["milestones"]:
            errors.append(f"{rid}: unknown milestone {milestone!r}")
        if not split(need_ids):
            errors.append(f"{rid}: serves no user need")
        errors += [f"{rid}: unknown need {n}" for n in split(need_ids) if n not in needs]
        if rid not in data["verify"]:
            errors.append(f"{rid}: no verification")
    for rid, (methods, activities) in data["verify"].items():
        if rid not in reqs:
            errors.append(f"{rid}: verified but not a requirement")
        if not set(split(methods)) <= METHODS:
            errors.append(f"{rid}: unknown method in {methods!r}")
        cited = re.findall(r"HV-\d{2}", activities)
        errors += [f"{rid}: unknown study {h}" for h in cited if h not in studies]
        if ("V" in split(methods)) != bool(cited):
            errors.append(f"{rid}: method V and a cited HV study must go together")
    for need in needs:
        if not any(need in split(r[3]) for r in reqs.values()):
            errors.append(f"{need}: no requirement")
        if not any(need in split(s[3]) for s in studies.values()):
            errors.append(f"{need}: no validation study")
    for hid, study in studies.items():
        errors += [f"{hid}: unknown need {n}" for n in split(study[3]) if n not in needs]
    for kind in ("risks", "sources"):
        for key, cells in data[kind].items():
            if not split(cells[-1]):
                errors.append(f"{key}: no requirement")
            errors += [
                f"{key}: unknown requirement {r}" for r in split(cells[-1]) if r not in reqs
            ]
    for key, (_, _, impact, controls) in data["risks"].items():
        covered = any("V" in split(data["verify"].get(r, [""])[0]) for r in split(controls))
        if impact == "H" and not covered:
            errors.append(f"{key}: high impact, but no control is in a validation study")
    return data, errors


def to_csv(data: dict[str, dict[str, list[str]]]) -> str:
    """Return the requirement-level matrix as CSV."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "id",
            "priority",
            "milestone",
            "requirement",
            "needs",
            "sources",
            "risks",
            "methods",
            "activities",
        ]
    )
    for rid, (text, priority, milestone, needs) in data["reqs"].items():
        linked = [
            ", ".join(k for k, c in data[kind].items() if rid in split(c[-1]))
            for kind in ("sources", "risks")
        ]
        writer.writerow([rid, priority, milestone, text, needs, *linked, *data["verify"][rid]])
    return buffer.getvalue()


def table(header: list[str], body: list[list[str]]) -> list[str]:
    """Return a Markdown table."""
    return [
        "| " + " | ".join(header) + " |",
        "|" + "---|" * len(header),
        *("| " + " | ".join(cell or "–" for cell in row) + " |" for row in body),
        "",
    ]


def to_markdown(data: dict[str, dict[str, list[str]]]) -> str:
    """Return the readable trace matrices."""
    reqs, studies, verify = data["reqs"], data["studies"], data["verify"]
    needs = {n: re.sub(r"\*\*", "", c[0]) for n, c in data["needs"].items()}
    out = [
        "# IBIF QA Hub: Trace Matrices",
        "",
        "Generated by `python tools/traceability.py` from PLAN.md, VV_PLAN.md, and",
        "SOURCE_REVIEW.md. Do not edit by hand.",
        "",
        f"{len(needs)} user needs, {len(reqs)} requirements "
        f"({sum(r[1] == 'M' for r in reqs.values())} must), {len(studies)} validation studies, "
        f"{len(data['risks'])} risks, {len(data['sources'])} source items.",
        "",
        "## 1. User needs → requirements → validation",
        "",
        *table(
            ["Need", "Summary", "Requirements", "Validated by"],
            [
                [
                    n,
                    text,
                    ", ".join(r for r, c in reqs.items() if n in split(c[3])),
                    ", ".join(h for h, c in studies.items() if n in split(c[3])),
                ]
                for n, text in needs.items()
            ],
        ),
        "## 2. Requirements → source, need, risk, and verification",
        "",
        f"Methods: {METHOD_NAMES}. The full text is in [traceability.csv](traceability.csv).",
        "",
        *table(
            ["Requirement", "Pri", "MS", "Sources", "Needs", "Risks", "Methods", "Studies"],
            [
                [
                    r,
                    c[1],
                    c[2],
                    ", ".join(k for k, s in data["sources"].items() if r in split(s[-1])),
                    c[3],
                    ", ".join(k for k, s in data["risks"].items() if r in split(s[-1])),
                    verify[r][0],
                    ", ".join(re.findall(r"HV-\d{2}", verify[r][1])),
                ]
                for r, c in reqs.items()
            ],
        ),
        "## 3. Risks → controls → verification",
        "",
        *table(
            ["Risk", "Description", "L", "I", "Controls (methods)"],
            [
                [k, c[0], c[1], c[2], ", ".join(f"{r} ({verify[r][0]})" for r in split(c[3]))]
                for k, c in data["risks"].items()
            ],
        ),
        "## 4. Milestones → requirements verified",
        "",
        *table(
            ["Milestone", "Must", "Should or could"],
            [
                [
                    m,
                    ", ".join(r for r, c in reqs.items() if c[2] == m and c[1] == "M"),
                    ", ".join(r for r, c in reqs.items() if c[2] == m and c[1] != "M"),
                ]
                for m in data["milestones"]
            ],
        ),
    ]
    return "\n".join(out).rstrip() + "\n"


def main() -> int:
    """Check the documents and write or compare the generated files."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true", help="do not write; fail if stale")
    check = parser.parse_args().check
    data, errors = load()
    if errors:
        print("traceability errors:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    status = 0
    for name, text in {
        "traceability.csv": to_csv(data),
        "TRACE_MATRICES.md": to_markdown(data),
    }.items():
        path = DOCS / name
        if not check:
            path.write_text(text, encoding="utf-8", newline="")
        elif not path.exists() or path.read_text("utf-8") != text:
            print(f"docs/{name} is stale; run: python tools/traceability.py", file=sys.stderr)
            status = 1
    print({k: len(v) for k, v in data.items()})
    return status


if __name__ == "__main__":
    raise SystemExit(main())
