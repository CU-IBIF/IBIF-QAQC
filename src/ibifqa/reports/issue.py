"""Issuing reports: a new revision each time, never over an old one (REP-06)."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ibifqa.reports.content import Report
from ibifqa.reports.render import to_html, to_pdf
from ibifqa.services.schedule import RuleError
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import utc_now
from ibifqa.store.records import Reader, Record, Writer

KIND = "report"
DRAFT = "Draft, not issued. Nothing refers to it."


@dataclass(frozen=True)
class Drawn:
    """A report ready to be issued."""

    report: Report
    base: int
    """The revision it replaces, or 0."""
    replaces: str
    html: bytes
    pdf: bytes


def draw(reader: Reader, report: Report, reason: str, *, today: str = "") -> Drawn:
    """Draw a report as its next revision, naming the one it replaces."""
    old = reader.get(KIND, report.id)
    revision = old.revision + 1 if old else 1
    mark = f"Issued {today or utc_now()[:10]}, revision {revision}."
    replaces = ""
    if old:
        if not reason.strip():
            raise RuleError("This report was issued before. Say why it is issued again.")
        replaces = f"revision {old.revision} of {old.at[:10]} (PDF {old.data['pdf_sha256'][:12]})"
        mark += f" Replaces {replaces}: {reason.strip()}"
    return Drawn(report, revision - 1, replaces, to_html(report, mark), to_pdf(report, mark))


def issue(writer: Writer, folder: DataFolder, drawn: Drawn, reason: str) -> Record:
    """Store both files under their hash and record the revision."""
    report = drawn.report
    stored: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as place:
        for kind, content in (("html", drawn.html), ("pdf", drawn.pdf)):
            path = Path(place) / f"report.{kind}"
            path.write_bytes(content)
            stored[f"{kind}_sha256"], stored[kind] = folder.add_evidence(path)
    data = {
        "id": report.id,
        "kind": report.kind,
        "title": report.title,
        "subject": report.subject,
        "replaces": drawn.replaces or None,
        "records": writer.last_seq(),
        **stored,
    }
    return writer.put(KIND, report.id, data, base=drawn.base, reason=reason or "issued")


def issued(reader: Reader) -> list[Record]:
    """Return every revision of every report, newest first."""
    return reader.history(KIND)[::-1]


def file_name(record: Record, kind: str) -> str:
    """Return a name for a copy of an issued report."""
    return f"{record.id}_r{record.revision}.{kind}"
