"""Drawing a report as HTML and as PDF (REP-04)."""

from __future__ import annotations

import base64
import functools
import html
import io
from collections.abc import Sequence
from typing import Any

from ibifqa.reports.charts import FONTS
from ibifqa.reports.content import Report, Section

_STYLE = """
body{font:15px/1.45 system-ui,sans-serif;max-width:1000px;
margin:2em auto;padding:0 1em;color:#191919}
h1{font-size:1.5em;margin-bottom:.1em}h2{font-size:1.15em;margin-top:1.8em}
table{border-collapse:collapse;width:100%;font-size:.88em}
th,td{text-align:left;vertical-align:top;padding:.35em .6em;border-bottom:1px solid #d9d9d9}
th{border-bottom:2px solid #8a8a8a}img{max-width:100%}figure{margin:1.2em 0}
.note,figcaption{color:#5c5c5c;font-size:.88em}
.mark{border-left:4px solid #8a8a8a;padding:.3em .8em}
"""


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _is_empty(section: Section) -> bool:
    return not section.table and not section.pictures


def to_html(report: Report, mark: str) -> bytes:
    """Return a report as one file without links to anything else."""
    e = html.escape
    parts = [
        f"<h1>{e(report.title)}</h1><p class='note'>{e(report.id)} · {e(report.subject)}</p>",
        f"<p class='mark'>{e(mark)}</p>",
    ]
    for section in report.sections:
        parts.append(f"<h2>{e(section.title)}</h2>")
        parts += [f"<p>{e(line)}</p>" for line in section.text]
        if section.table:
            head = "".join(f"<th scope='col'>{e(c)}</th>" for c in section.table.columns)
            rows = "".join(
                "<tr>" + "".join(f"<td>{e(_text(v))}</td>" for v in row) + "</tr>"
                for row in section.table.rows
            )
            parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>")
        for picture in section.pictures:
            data = base64.b64encode(picture.png).decode()
            notes = "<br>".join(e(n) for n in picture.notes)
            alt = e(f"{picture.title} over time. {picture.notes[0]}", quote=True)
            parts.append(
                f"<figure><strong>{e(picture.title)}</strong><br>"
                f"<img alt='{alt}' src='data:image/png;base64,{data}'>"
                f"<figcaption>{notes}</figcaption></figure>"
            )
        if _is_empty(section) and not section.text:
            parts.append(f"<p>{e(section.empty)}</p>")
    facts = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in report.made_from)
    parts.append(f"<h2>Where this comes from</h2><table>{facts}</table>")
    page = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{e(report.title)}</title><style>{_STYLE}</style></head>"
        f"<body>{''.join(parts)}</body></html>"
    )
    return page.encode()


@functools.cache
def _fonts() -> None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont("Hub", f"{FONTS}/DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("Hub-Bold", f"{FONTS}/DejaVuSans-Bold.ttf"))


def _widths(columns: Sequence[str], rows: Sequence[Sequence[Any]], total: float) -> list[float]:
    """Share the width of the page by how much text each column has."""
    needed = []
    for i, column in enumerate(columns):
        cells = [_text(r[i]) for r in rows]
        word = max((len(w) for c in [column, *cells] for w in c.split()), default=1)
        longest = max((len(c) for c in cells), default=1)
        needed.append(max(min(word, 26), min(longest, 60) ** 0.8, len(column) * 0.9, 4) + 2)
    return [total * n / sum(needed) for n in needed]


def to_pdf(report: Report, mark: str) -> bytes:
    """Return a report as PDF, with its name and page number on every page."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import (
        Image,
        KeepTogether,
        LongTable,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        TableStyle,
    )

    _fonts()
    body = ParagraphStyle("body", fontName="Hub", fontSize=9, leading=12.5, spaceAfter=4)
    small = ParagraphStyle("small", body, fontSize=7.5, leading=9.5, spaceAfter=0)
    small.splitLongWords = 1
    grey = ParagraphStyle("grey", small, textColor=colors.HexColor("#5c5c5c"), spaceAfter=3)
    bold = ParagraphStyle("bold", small, fontName="Hub-Bold")
    head = ParagraphStyle(
        "head",
        body,
        fontName="Hub-Bold",
        fontSize=11.5,
        leading=15,
        spaceBefore=12,
        keepWithNext=1,
    )
    top = ParagraphStyle("top", head, fontSize=15, leading=19, spaceBefore=0)
    width = LETTER[0] - 36 * mm
    e = html.escape

    def table(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> LongTable:
        cells = [[Paragraph(e(c), bold) for c in columns]] if any(columns) else []
        cells += [[Paragraph(e(_text(v)), small) for v in row] for row in rows]
        line = colors.HexColor("#d9d9d9")
        return LongTable(
            cells,
            colWidths=_widths(columns, rows, width),
            repeatRows=1 if any(columns) else 0,
            splitInRow=1,  # a long note may be longer than a page
            style=TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.4, line),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ]
            ),
        )

    story: list[Any] = [
        Paragraph(e(report.title), top),
        Paragraph(e(f"{report.id} · {report.subject}"), grey),
        Paragraph(e(mark), body),
    ]
    for section in report.sections:
        story.append(Paragraph(e(section.title), head))
        story += [Paragraph(e(line), body) for line in section.text]
        if section.table:
            story.append(table(section.table.columns, section.table.rows))
        for picture in section.pictures:
            drawn = Image(io.BytesIO(picture.png))
            scale = min(width / drawn.imageWidth, 95 * mm / drawn.imageHeight)
            drawn.drawWidth, drawn.drawHeight = drawn.imageWidth * scale, drawn.imageHeight * scale
            drawn.hAlign = "LEFT"
            notes = [Paragraph(e(n), grey) for n in picture.notes]
            story.append(
                KeepTogether([Paragraph(e(picture.title), bold), drawn, *notes, Spacer(1, 8)])
            )
        if _is_empty(section) and not section.text:
            story.append(Paragraph(e(section.empty), body))
    facts = [table(["", ""], report.made_from)] if report.made_from else []
    story.append(KeepTogether([Paragraph("Where this comes from", head), *facts]))

    def footer(canvas: Canvas, document: Any) -> None:
        canvas.setFont("Hub", 7)
        canvas.setFillGray(0.35)
        canvas.drawString(18 * mm, 10 * mm, f"{report.id} · {mark}"[:120])
        canvas.drawRightString(LETTER[0] - 18 * mm, 10 * mm, f"Page {document.page}")

    out = io.BytesIO()
    SimpleDocTemplate(
        out,
        pagesize=LETTER,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=18 * mm,
        title=report.title,
        author="IBIF QA Hub",
        subject=report.id,
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
