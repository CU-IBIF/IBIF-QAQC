"""Levey-Jennings charts, on the page and as pictures (CTL-01, REP-05)."""

from __future__ import annotations

import functools
from collections.abc import Sequence
from datetime import date, timedelta
from importlib.resources import files
from textwrap import wrap
from typing import Any

import altair as alt
import pandas as pd

from ibifqa.services import control
from ibifqa.services.control import Judged
from ibifqa.services.results import Series

FONT = "DejaVu Sans"
FONTS = str(files("ibifqa") / "fonts")

GREY, LINE, WARN, BAD = "#666666", "#257de0", "#fbb315", "#dc3c3d"
LOOKS = {
    "Pass": (LINE, "circle"),
    "Baseline": (LINE, "square"),
    "Pending": ("#9c9c9c", "circle"),
    "Warning": (WARN, "triangle-up"),
    "Fail": (BAD, "cross"),
    "Invalid": ("#c2c2c2", "diamond"),
}
"""Colour and shape of each assessment, so that neither is needed alone (NFR-13)."""


def chart(series: Series, judged: list[Judged], visits: list[date]) -> alt.LayerChart:
    """Draw a Levey-Jennings chart."""
    unit = f"{series.name} ({series.unit})" if series.unit else series.name
    points = pd.DataFrame(
        [
            {
                "day": pd.Timestamp(j.point.day),
                "value": j.point.value,
                "assessment": j.assessment,
                "why": j.why,
                "task": j.point.task,
            }
            for j in judged
        ]
    )
    days = alt.Axis(
        grid=False, format="%d %b %y", labelFlush=False, labelOverlap=True, tickCount=8
    )
    x = alt.X("day:T", title=None, axis=days)
    lined = any(result.baseline for result in judged)  # the SD lines serve as the grid
    axis = alt.Axis(gridColor="#e7e7e7", format="~g", grid=not lined)
    y = alt.Y(
        "value:Q",
        title=unit,
        scale=alt.Scale(zero=False),
        axis=axis,
    )
    layers: list[Any] = [*_limits(judged)]
    if visits:
        marks = pd.DataFrame({"day": pd.to_datetime(visits), "event": "Service"})
        rule = alt.Chart(marks).encode(x="day:T")
        layers.append(rule.mark_rule(color=GREY, strokeWidth=1.5))
        names = rule.mark_text(align="right", dx=-4, y=14, color=GREY)
        layers.append(names.encode(text="event:N"))
    base = alt.Chart(points)
    usable = base.transform_filter(alt.datum.assessment != "Invalid")
    layers.append(usable.mark_line(color=LINE, strokeWidth=2).encode(x=x, y=y))
    present = [a for a in LOOKS if a in set(points["assessment"])]
    layers.append(
        base.mark_point(size=90, filled=True, opacity=1, stroke="white", strokeWidth=1).encode(
            x=x,
            y=y,
            color=alt.Color(
                "assessment:N",
                title=None,
                scale=alt.Scale(domain=present, range=[LOOKS[a][0] for a in present]),
            ),
            shape=alt.Shape(
                "assessment:N",
                title=None,
                scale=alt.Scale(domain=present, range=[LOOKS[a][1] for a in present]),
            ),
            tooltip=[
                alt.Tooltip("day:T", title="Taken"),
                alt.Tooltip("value:Q", title=unit, format=".4~g"),
                alt.Tooltip("assessment:N", title="Assessment"),
                alt.Tooltip("why:N", title="Why"),
                alt.Tooltip("task:N", title="Task"),
            ],
        )
    )
    drawn: alt.LayerChart = (
        alt.layer(*layers).properties(height=320).configure_legend(orient="top")
    )
    return drawn


def _limits(judged: list[Judged]) -> list[alt.Chart]:
    """Return lines for mean, 1 to 3 SD, and approved limits, each over the time it held."""
    rows, last = [], judged[-1].point.day + timedelta(days=7)
    spans: dict[tuple[str, str], tuple[Any, date, date]] = {}
    for result in judged:
        for kind, record in (("baseline", result.baseline), ("limit", result.limit)):
            if record is not None:
                first = spans.get((kind, record.id), (record, result.point.day, last))[1]
                spans[kind, record.id] = (record, first, result.point.day)
    newest = {k: max(s[2] for (n, _), s in spans.items() if n == k) for k in {n for n, _ in spans}}
    for (kind, _), (record, first, end) in spans.items():
        until = last if end == newest[kind] else end
        data = record.data
        if kind == "baseline":
            for n in range(-3, 4):
                name = "mean" if n == 0 else f"{n:+d} SD"
                rows.append((data["mean"] + n * data["sd"], name, first, until, "spread"))
            continue
        scale = 1.0
        if data["relative"]:
            means = [r.baseline.data["mean"] for r in judged if r.limit is record and r.baseline]
            if not means:
                continue
            scale = means[-1] / 100
        for side in ("low", "high"):
            if data[side] is not None:
                label = f"limit {data[side] * scale:.4g}"
                rows.append((data[side] * scale, label, first, until, "limit"))
    if not rows:
        return []
    frame = pd.DataFrame(rows, columns=["value", "name", "from", "to", "kind"])
    frame["from"], frame["to"] = pd.to_datetime(frame["from"]), pd.to_datetime(frame["to"])
    lines = alt.Chart(frame).encode(x="from:T", x2="to:T", y="value:Q")
    inner = frame["name"].isin(["-1 SD", "+1 SD"])
    names = alt.Chart(frame[(~inner) & (frame["to"] == frame["to"].max())])
    return [
        lines.transform_filter(alt.datum.kind == "spread").mark_rule(
            color="#c2c2c2", strokeWidth=1
        ),
        lines.transform_filter(alt.datum.kind == "limit").mark_rule(
            color=GREY, strokeWidth=1.5, strokeDash=[6, 4]
        ),
        names.mark_text(align="left", dx=4, color=GREY).encode(
            x="to:T", y="value:Q", text="name:N"
        ),
    ]


def described(series: Series, judged: Sequence[Judged]) -> list[str]:
    """Say what a chart shows: what its results share, baselines, and limits (REP-05)."""
    lines = [control.title(series), " ".join(filter(None, [series.tool, series.analysis[:8]]))]
    baselines = {j.baseline.id: j.baseline.data for j in judged if j.baseline}
    limits = {j.limit.id: control.limits_text(j.limit) for j in judged if j.limit}
    lines.append(
        "Baseline: "
        + (
            "; ".join(
                f"{i}, mean {d['mean']:.4g}, SD {d['sd']:.2g}, from {d['start']}"
                for i, d in baselines.items()
            )
            or "none approved"
        )
    )
    lines.append("Limit: " + ("; ".join(limits.values()) or "none approved"))
    return lines


@functools.cache
def _fonts_ready() -> None:
    import vl_convert

    vl_convert.register_font_directory(FONTS)


def picture(series: Series, judged: list[Judged], visits: list[date], source: str = "") -> bytes:
    """Return a chart as PNG that says by itself what it shows. Nothing is sent anywhere."""
    import vl_convert

    _fonts_ready()
    drawn = chart(series, judged, visits).properties(width=640, height=260)
    if source:
        notes = [*described(series, judged), f"IBIF QA Hub {source}"]
        title = alt.TitleParams(
            series.name,
            subtitle=[part for line in notes for part in wrap(line, 105)],
            anchor="start",
            fontSize=15,
            subtitleColor=GREY,
            offset=12,
        )
        drawn = drawn.properties(title=title)
    spec = drawn.configure(font=FONT, background="white", padding=10)
    spec = spec.configure_legend(orient="top")
    return bytes(vl_convert.vegalite_to_png(spec.to_json(), scale=2))
