"""Importing and exporting the QA workbook (REP-01, REP-02).

An import is planned first, without changing anything. The plan says what
happens to every row: each one read is new, changed, the same, kept as the hub
has it, in conflict, or refused, and the counts must add up.
"""

from __future__ import annotations

import hashlib
import io
import re
import warnings
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from ibifqa.adapters.layout import SHEETS, Column, Sheet
from ibifqa.shared.files import atomic_write
from ibifqa.store.records import Reader, Record, Writer

IMPORTED = "imported from "
"""Start of the reason of every imported revision."""

Row = dict[str, Any]

EXTRA = "extra"
"""Key under which values from columns the hub does not know are kept."""


class WorkbookError(ValueError):
    """The file cannot be read as a QA workbook."""


@dataclass
class SheetReport:
    """What an import does with one sheet."""

    sheet: str
    rows: int = 0
    counts: Counter[str] = field(default_factory=Counter)
    """``new``, ``changed``, ``same``, ``kept``, ``conflict``, ``refused``."""
    missing: int = 0
    """Records imported before that are not in this file; they stay in the hub."""
    problems: list[str] = field(default_factory=list)
    """Refused rows and conflicts, by row number."""
    notes: list[str] = field(default_factory=list)
    """Values converted or not on a list."""

    @property
    def adds_up(self) -> bool:
        """Whether every row that was read is accounted for."""
        return sum(self.counts.values()) == self.rows


@dataclass(frozen=True)
class Put:
    """A record to write."""

    kind: str
    id: str
    data: dict[str, Any]
    base: int


@dataclass
class Plan:
    """A checked import, ready to apply."""

    name: str
    sha256: str
    reports: list[SheetReport]
    puts: list[Put]

    @property
    def reason(self) -> str:
        """Reason written to every revision."""
        return f"{IMPORTED}{self.name} ({self.sha256[:12]})"


def _date(value: Any) -> str | None:
    """Return a date as ISO text, or None if it is not one."""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else str(value)
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?", text):
        try:
            return _date(datetime.fromisoformat(text))
        except ValueError:
            return None
    return None


def _value(column: Column, value: Any, notes: Counter[str]) -> Any:
    """Convert one cell; raise ValueError if it does not fit its column."""
    if isinstance(value, str):
        value = value.strip()
    if value is None or value == "":
        return None
    if column.type != "text" and str(value).upper() in {"NA", "N/A", "-"}:
        notes[f"{column.header}: {value!r} read as empty"] += 1
        return None
    if column.type in {"date", "loose"}:
        found = _date(value)
        if found is None and column.type == "date":
            raise ValueError(f"{column.header}: {value!r} is not a date (YYYY-MM-DD)")
        if found is not None and isinstance(value, str):
            notes[f"{column.header}: dates stored as text"] += 1
        return found if found is not None else str(value)
    if column.type == "number":
        if isinstance(value, bool) or not isinstance(value, int | float | str):
            raise ValueError(f"{column.header}: {value!r} is not a number")
        if isinstance(value, str):
            try:
                value = float(value)
            except ValueError:
                raise ValueError(f"{column.header}: {value!r} is not a number") from None
            notes[f"{column.header}: numbers stored as text"] += 1
        if value != value or value in {float("inf"), float("-inf")}:
            raise ValueError(f"{column.header}: not a number")
        return int(value) if float(value).is_integer() else float(value)
    if isinstance(value, datetime | date):
        return _date(value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if column.choices and str(value) not in column.choices:
        if column.key == "status" and "In progress" in column.choices and "Done" in column.choices:
            raise ValueError(f"{column.header}: {value!r} is not a known status")
        notes[f"{column.header}: {value!r} is not on the workbook's list, kept as it is"] += 1
    return str(value)


def _natural(sheet: Sheet, data: dict[str, Any]) -> tuple[str, ...]:
    return tuple("" if data.get(k) is None else str(data[k]) for k in sheet.keys)


def _new_id(sheet: Sheet, natural: tuple[str, ...], ordinal: int) -> str:
    if sheet.unique:
        return natural[0]
    digest = hashlib.sha256("\x1f".join((sheet.kind, *natural, str(ordinal))).encode())
    return f"{sheet.prefix}-{digest.hexdigest()[:10]}"


def _index(sheet: Sheet, reader: Reader) -> dict[tuple[tuple[str, ...], int], Record]:
    """Find existing records by what tells rows apart, whatever their ID."""
    seen: Counter[tuple[str, ...]] = Counter()
    found = {}
    for record in reader.all(sheet.kind):
        natural = _natural(sheet, record.data)
        found[natural, seen[natural]] = record
        seen[natural] += 1
    return found


def _rows(sheet: Sheet, shown: Any, raw: Any, report: SheetReport) -> list[tuple[int, dict]]:  # type: ignore[type-arg]
    """Read a sheet into records' data, refusing rows that do not fit."""
    headers = {
        str(c.value).strip(): i for i, c in enumerate(next(shown.iter_rows(max_row=1))) if c.value
    }
    if absent := [c.header for c in sheet.columns if c.header not in headers and not c.formula]:
        raise WorkbookError(f"sheet {sheet.name}: missing column(s) {', '.join(absent)}")
    known = {c.header for c in sheet.columns}
    extra = {h: i for h, i in headers.items() if h not in known}
    if extra:
        report.notes.append(f"extra column(s) kept with the records: {', '.join(extra)}")
    notes: Counter[str] = Counter()
    rows = []
    pairs = zip(shown.iter_rows(min_row=2), raw.iter_rows(min_row=2), strict=True)
    for number, (cells, sources) in enumerate(pairs, start=2):
        values = {h: cells[i].value for h, i in headers.items()}
        for column in sheet.columns:
            typed = column.formula and sources[headers.get(column.header, 0)].data_type != "f"
            if typed and column.header in headers and values[column.header] not in (None, ""):
                notes[f"{column.header}: typed instead of calculated; the hub calculates it"] += 1
        filled = [c for c in sheet.columns if not c.formula and values[c.header] not in (None, "")]
        for header, i in headers.items():
            uncalculated = sources[i].data_type == "f" and cells[i].value is None
            if uncalculated and not (header in known and _computed(sheet, header)):
                notes[f"{header}: formula without a saved result"] += 1
        if not filled and not any(values[h] not in (None, "") for h in extra):
            continue
        report.rows += 1
        data: dict[str, Any] = {}
        try:
            for column in sheet.columns:
                if not column.formula:
                    data[column.key] = _value(column, values[column.header], notes)
            if sheet.unique and data[sheet.keys[0]] is None:
                raise ValueError(f"{sheet.column(sheet.keys[0]).header} is empty")
            if sheet.kind == "task" and (data["due"] is None or data["status"] is None):
                raise ValueError("a task needs a due date and a status")
        except ValueError as exc:
            report.counts["refused"] += 1
            report.problems.append(f"row {number} refused: {exc}")
            continue
        others = {h: str(values[h]) for h in extra if values[h] not in (None, "")}
        if others:
            data[EXTRA] = others
        rows.append((number, data))
    report.notes += [f"{text} ({count})" for text, count in notes.items()]
    return rows


def convert(column: Column, text: str) -> Any:
    """Convert typed text as an import would; raise ValueError if it does not fit."""
    return _value(column, text, Counter())


def _computed(sheet: Sheet, header: str) -> bool:
    return any(c.header == header and c.formula for c in sheet.columns)


def plan_import(path: Path, reader: Reader) -> Plan:
    """Check a workbook against the records, without changing either.

    Raises
    ------
    WorkbookError
        If the file is not a workbook or a known sheet lacks a column.
    """
    content, shown, raw = _open(path)
    plan = Plan(path.name, hashlib.sha256(content).hexdigest(), [], [])
    names = {s.name for s in SHEETS}
    for sheet in SHEETS:
        report = SheetReport(sheet.name)
        plan.reports.append(report)
        if sheet.name not in shown.sheetnames:
            report.notes.append("this sheet is not in the file")
            continue
        rows = _rows(sheet, shown[sheet.name], raw[sheet.name], report)
        _compare(sheet, rows, reader, report, plan)
    for name in shown.sheetnames:
        if name not in names:
            plan.reports.append(SheetReport(name, notes=["unknown sheet, not imported"]))
    return plan


def read_rows(path: Path) -> tuple[dict[str, list[Row]], list[str]]:
    """Return the rows of every known sheet, and what could not be read."""
    _, shown, raw = _open(path)
    found, problems = {}, []
    for sheet in SHEETS:
        if sheet.name not in shown.sheetnames:
            problems.append(f"there is no sheet {sheet.name}")
            continue
        report = SheetReport(sheet.name)
        rows = _rows(sheet, shown[sheet.name], raw[sheet.name], report)
        found[sheet.name] = [data for _, data in rows]
        problems += [f"{sheet.name}, {text}" for text in report.problems]
    return found, problems


def _open(path: Path) -> tuple[bytes, Any, Any]:
    """Open a workbook twice: with the results of its formulas, and with the formulas."""
    try:
        content = path.read_bytes()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # openpyxl on styles it drops
            shown = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
            raw = openpyxl.load_workbook(io.BytesIO(content))
    except Exception as exc:  # openpyxl raises many kinds for a wrong file
        raise WorkbookError(f"{path.name} cannot be read as a workbook: {exc}") from exc
    if not {s.name for s in SHEETS} & set(shown.sheetnames):
        raise WorkbookError(f"{path.name} has none of the QA workbook's sheets")
    return content, shown, raw


def _compare(
    sheet: Sheet,
    rows: list[tuple[int, dict[str, Any]]],
    reader: Reader,
    report: SheetReport,
    plan: Plan,
) -> None:
    existing = _index(sheet, reader)
    seen: Counter[tuple[str, ...]] = Counter()
    found = set()
    for number, data in rows:
        natural = _natural(sheet, data)
        ordinal = seen[natural]
        seen[natural] += 1
        if sheet.unique and ordinal:
            report.counts["refused"] += 1
            report.problems.append(f"row {number} refused: {natural[0]} appears twice")
            continue
        record = existing.get((natural, ordinal))
        if record is None:
            report.counts["new"] += 1
            if sheet.kind == "task":
                data = {**data, "original_due": data["due"]}
            plan.puts.append(Put(sheet.kind, _new_id(sheet, natural, ordinal), data, 0))
            continue
        found.add(record.id)
        merged = {**record.data, **data}
        if merged == record.data:
            report.counts["same"] += 1
            continue
        last = _last_import(reader, record)
        if last is None or record.revision != last.revision:
            # The hub's record was changed after its last import.
            if last is not None and {**last.data, **data} == last.data:
                report.counts["kept"] += 1
            else:
                report.counts["conflict"] += 1
                differs = [k for k in data if record.data.get(k) != data[k]]
                report.problems.append(
                    f"row {number} ({record.id}): changed both here and in the hub "
                    f"({', '.join(differs)}); the hub's values were kept"
                )
            continue
        report.counts["changed"] += 1
        plan.puts.append(Put(sheet.kind, record.id, merged, record.revision))
    for record in existing.values():
        if record.id not in found and _last_import(reader, record) is not None:
            report.missing += 1


def _last_import(reader: Reader, record: Record) -> Record | None:
    if record.reason.startswith(IMPORTED):
        return record
    history = reader.history(record.kind, record.id)
    return next((r for r in reversed(history) if r.reason.startswith(IMPORTED)), None)


def apply_import(writer: Writer, plan: Plan) -> int:
    """Write a planned import; refused if a record changed since it was planned."""
    if not all(report.adds_up for report in plan.reports):
        raise WorkbookError("the counts of the import do not add up; nothing was imported")
    for put in plan.puts:
        writer.put(put.kind, put.id, put.data, base=put.base, reason=plan.reason)
    return len(plan.puts)


# --------------------------------------------------------------------- export


def _cell(column: Column, value: Any) -> Any:
    if value is None or column.type not in {"date", "loose"}:
        return value
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return value
    return moment if len(str(value)) > 10 else moment.date()


def export(
    reader: Reader, path: Path, filled: Mapping[tuple[str, str], Row] | None = None
) -> dict[str, int]:
    """Write all records in the workbook's layout; return the rows per sheet.

    ``filled`` holds values the hub works out, by sheet kind and record ID.
    """
    filled = filled or {}

    def complete(record: Record) -> Row:
        more = filled.get((record.kind, record.id), {})
        both = {**record.data.get(EXTRA, {}), **more.get(EXTRA, {})}
        return {**record.data, **more, EXTRA: both}

    book = openpyxl.Workbook()
    if book.active is not None:
        book.remove(book.active)
    counts = {}
    tasks = len(reader.all("task"))
    for sheet in SHEETS:
        records = [complete(r) for r in reader.all(sheet.kind)]
        page = book.create_sheet(sheet.name)
        extra = list(dict.fromkeys(h for r in records for h in r[EXTRA]))
        page.append([c.header for c in sheet.columns] + extra)
        for number, record in enumerate(records, start=2):
            for i, column in enumerate(sheet.columns, start=1):
                if column.formula:
                    text = column.formula.format(r=number, n=max(tasks + 1, 2))
                    page.cell(number, i, text)
                    continue
                value = _cell(column, record.get(column.key))
                cell = page.cell(number, i, value)
                _as_text(cell, value)
            for i, header in enumerate(extra, start=len(sheet.columns) + 1):
                value = record[EXTRA].get(header)
                _as_text(page.cell(number, i, value), value)
        _style(page, sheet, len(records))
        counts[sheet.name] = len(records)
    buffer = io.BytesIO()
    book.save(buffer)
    atomic_write(path, buffer.getvalue())
    return counts


def _as_text(cell: Any, value: Any) -> None:
    """Keep text that starts with "=" from becoming a formula."""
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"
        cell.quotePrefix = True


def _style(page: Any, sheet: Sheet, rows: int) -> None:
    page.freeze_panes = "A2"
    for i, column in enumerate(sheet.columns, start=1):
        letter = get_column_letter(i)
        wide = max((len(str(c.value or "")) for c in page[letter]), default=0)
        page.column_dimensions[letter].width = min(max(wide + 2, 10), 48)
        if column.choices and rows:
            rule = DataValidation("list", formula1=f'"{",".join(column.choices)}"')
            rule.add(f"{letter}2:{letter}{rows + 1}")
            page.add_data_validation(rule)
    for cell in page[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDE6EE")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
