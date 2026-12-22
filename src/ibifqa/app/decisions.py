"""The pages Status and Review, and what every signature has in common."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pandas as pd
import streamlit as st

from ibifqa.app.context import PROBLEMS, Context
from ibifqa.services import collect, control, results, signing, status
from ibifqa.store.records import Record, Writer

Sign = Callable[[Writer, str, bool], Any]


def sign_box(ctx: Context, label: str, key: str, apply: Sign, *, own: bool = False) -> None:
    """Ask an approver for the passphrase and sign; ``own`` if they made the record."""
    me = ctx.reader.get("person", ctx.actor.account.lower())
    if signing.role(me) != "Approver":
        names = ", ".join(str(p.data["name"]) for p in signing.approvers(ctx.reader))
        st.caption(f"{label}: needs an approver ({names or 'nobody is named yet; see Settings'}).")
        return
    if not signing.has_passphrase(ctx.reader, ctx.actor.account):
        st.caption(f"{label}: set your signing passphrase on the **Settings** page first.")
        return
    with st.form(f"sign.{key}", clear_on_submit=True):
        agreed = True
        if own:
            agreed = st.checkbox("I made this myself. The other approver should sign if possible.")
        passphrase = st.text_input("Your signing passphrase", type="password")
        pressed = st.form_submit_button(label, disabled=ctx.blocked, help=ctx.why)
    if pressed and ctx.save(
        label.lower(), lambda w: apply(w, passphrase, own and agreed), f"Signed: {label.lower()}."
    ):
        st.rerun()


# ----------------------------------------------------------------- status board


def board(ctx: Context) -> None:
    """Show which instruments can be used."""
    st.title("Status")
    today = date.today()
    try:
        lines = status.board(ctx.reader, ctx.overview().alerts, today)
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    if not lines:
        st.info("There are no instruments yet. Import the workbook on the **Data** page.")
        return
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Status": f"{status.SYMBOLS[n.state]} {n.state}",
                    "Microscope": n.name,
                    "Only": n.mode,
                    "Since": n.since if n.state != status.FIT else "",
                    "Reason": n.reason,
                }
                for n in lines
            ]
        ),
        hide_index=True,
        height="content",
    )
    st.caption(
        "Worked out from finished checks, problems, and service visits. To hold a microscope "
        "or one mode, change its problem on the **Problems** page."
    )
    st.download_button(
        "Page for microscope users",
        status.page(lines, today),
        f"microscope-status-{today.isoformat()}.html",
        "text/html",
        help="One file to put where users can open it. It keeps the state of today.",
    )


# ---------------------------------------------------------------- weekly review


def review(ctx: Context) -> None:
    """Show everything the weekly review looks at; only warnings need a decision."""
    st.title("Review")
    today = date.today()
    try:
        view = ctx.overview()
        found = status.summary(ctx.reader, ctx.forms(), today)
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    last = f"since the last review on {found.since}" if found.since else "so far; first review"
    cells = st.columns(4)
    cells[0].metric("To decide", len(view.alerts))
    cells[1].metric("Open problems", len(found.problems))
    cells[2].metric("Overdue tasks", len(found.overdue))
    cells[3].metric("New results", found.new, help=last)
    if view.alerts:
        _decide(ctx, list(view.alerts))
    else:
        st.success("No warnings or failures to decide on.")
    for name, lines in (
        ("Open problems", found.problems),
        ("Overdue tasks", found.overdue),
        ("Missing links", found.links),
        ("Also", found.other),
    ):
        if lines:
            with st.expander(f"{name} ({len(lines)})", expanded=name == "Missing links"):
                st.markdown("\n".join(f"- {line}" for line in lines))
    note = st.text_input("Note (optional)", key="review.note")
    if st.button("Review done", type="primary", disabled=ctx.blocked, help=ctx.why) and ctx.save(
        "weekly review",
        lambda w: status.finish_review(w, found, len(view.alerts), note, today),
        "The review was recorded and this week's review task is done.",
    ):
        st.rerun()


def _decide(ctx: Context, alerts: list[control.Alert]) -> None:
    st.subheader("To decide")
    table = pd.DataFrame(
        [
            {
                "action": None,
                "reason": "",
                "what": "; ".join(a.findings),
                "asset": a.asset,
                "task": a.task,
                "day": a.day,
            }
            for a in alerts
        ]
    )
    table["action"] = table["action"].astype(object)
    edited = st.data_editor(
        table,
        hide_index=True,
        disabled=["what", "asset", "task", "day"],
        column_config={
            "action": st.column_config.SelectboxColumn(
                "Decision", options=[control.ACCEPT, control.PROBLEM]
            ),
            "reason": st.column_config.TextColumn("Why", width="medium"),
            "what": st.column_config.TextColumn("Finding", width="large"),
            "asset": "Instrument",
            "task": "Task",
            "day": st.column_config.DateColumn("Taken", format="D MMM"),
        },
        key=f"decide.{hash(tuple(a.id for a in alerts))}",
    )
    chosen = [
        (alert, str(row["action"]), str(row["reason"] or ""))
        for alert, row in zip(alerts, edited.to_dict("records"), strict=True)
        if isinstance(row["action"], str)
    ]
    st.caption(
        "**Accept** needs a reason. **Open a problem** adds it to the Problems page; "
        "nothing is held until you say so there."
    )
    if st.button(
        f"Save {len(chosen)} decision(s)", disabled=ctx.blocked or not chosen, help=ctx.why
    ) and ctx.save(
        "review decisions",
        lambda w: control.decide(w, chosen),
        f"{len(chosen)} decision(s) were saved.",
    ):
        st.rerun()


# --------------------------------------------------------------- qualification


def methods(ctx: Context) -> None:
    """Show whether each widget is qualified on each instrument, and sign that it is."""
    known = control.methods(ctx.reader)
    if not known:
        st.info("Methods appear here once their first results are filed.")
        return
    states = {m.id: control.qualified(ctx.reader, m) for m in known}
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Method": m.id,
                    "Qualified": "✔ Yes" if states[m.id][0] else "✖ No",
                    "Why": states[m.id][1],
                    "Version": m.software,
                    "Profile": m.profile,
                    "Lot": m.lot,
                }
                for m in known
            ]
        ),
        hide_index=True,
    )
    st.caption(
        "A new version, profile, or lot ends the qualification until someone has looked at it."
    )
    waiting = [m for m in known if not states[m.id][0]]
    if not waiting:
        return
    names = {m.id: m for m in waiting}
    method = names[str(st.selectbox("Qualify", list(names)))]
    proof = st.text_input("Studies or reports it rests on", key=f"proof.{method.id}")
    sign_box(
        ctx,
        f"Qualify {method.id}",
        f"qualify.{method.id}",
        lambda w, passphrase, own: control.qualify(w, method, proof, passphrase),
    )


# ----------------------------------------------------------------------- limits


def _limit_values(ctx: Context) -> dict[str, tuple[str, str]]:
    """Return what a limit can be set for: ID, name, and unit; the facility's readings first."""
    found: dict[str, tuple[str, str]] = {}
    for form in ctx.forms().forms.values():
        for asked in (form.get("lines", {}), form.get("readings", {})):
            found |= {str(k): (str(k), str(u)) for k, u in asked.items()}
    found[collect.CO2_ERROR] = (collect.CO2_ERROR, "pp")
    metrics = results.load_metrics(ctx.config("metrics.yaml"))
    return found | {m.id: (m.name, m.unit) for m in metrics.values()}


def limits(ctx: Context) -> None:
    """Show the limits in force, change them, and show every change so far."""
    try:
        values = _limit_values(ctx)
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    today = date.today()
    present = control.limits_in_force(ctx.reader, today)
    if present:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Value": values.get(r.data["metric"], (r.data["metric"],))[0],
                        "Instrument": r.data["asset"] or "all",
                        "Channel or line": r.data["channel"] or "all",
                        "Limit": control.limits_text(r),
                        "Since": r.data["effective"],
                        "Source": r.data["source"],
                    }
                    for r in present
                ]
            ),
            hide_index=True,
        )
    else:
        st.info("No limit is in force, so no result can fail.")
    for record in ctx.reader.all("limit"):
        if record.data["status"] == "Proposed":
            _approve_limit(ctx, record)
    st.subheader("Set or change a limit")
    _set_limit(ctx, values)
    history = control.limit_history(ctx.reader)
    if history:
        st.subheader("Every change")
        for row in history:
            row["Value"] = values.get(row["Value"], (row["Value"],))[0]
        st.dataframe(pd.DataFrame(history), hide_index=True)
        st.caption(
            "A change never touches the limit before it, which still judges the results "
            "taken while it was in force."
        )


def _approve_limit(ctx: Context, record: Record) -> None:
    with st.container(border=True):
        st.write(f"**{record.id}** {record.data['metric']}: {control.limits_text(record)}")
        sign_box(
            ctx,
            f"Approve {record.id}",
            record.id,
            lambda w, passphrase, own: control.approve_limit(w, record, passphrase, own=own),
            own=signing.made_by_me(ctx.reader, record, ctx.actor.account),
        )
        if st.button("Give it up", key=f"drop.{record.id}", disabled=ctx.blocked) and ctx.save(
            f"limit {record.id}",
            lambda w: control.withdraw(w, record, "given up before approval"),
            f"{record.id} was given up.",
        ):
            st.rerun()


def _set_limit(ctx: Context, values: dict[str, tuple[str, str]]) -> None:
    left, middle, right = st.columns(3)
    chosen = str(left.selectbox("Value", list(values), format_func=lambda i: values[i][0]))
    unit = values[chosen][1]
    assets = ["", *(r.id for r in ctx.reader.all("asset"))]
    asset = str(middle.selectbox("Instrument", assets, format_func=lambda a: a or "all") or "")
    channel = right.text_input("Channel or laser line (empty for all)")
    before = control.present_limit(ctx.reader, chosen, asset, channel)
    data = before.data if before else {}
    key = f"{chosen}.{asset}.{channel}.{before.id if before else ''}"
    if before:
        st.caption(f"Now: {control.limits_text(before)}, from {data['effective']}.")
    low = left.number_input("At least", value=data.get("low"), format="%g", key=f"low.{key}")
    high = middle.number_input("At most", value=data.get("high"), format="%g", key=f"high.{key}")
    kinds = [False, True]
    relative = right.selectbox(
        "In",
        kinds,
        index=kinds.index(bool(data.get("relative"))),
        format_func=lambda r: "% of the baseline" if r else unit or "the value itself",
        key=f"relative.{key}",
    )
    source = left.text_input(
        "Source",
        data.get("source", ""),
        placeholder="manufacturer, protocol, facility decision",
        key=f"source.{key}",
    )
    effective = middle.date_input("In force from", date.today(), key=f"from.{key}")
    reason = right.text_input("Why it changes", key=f"why.{key}") if before else ""
    me = ctx.reader.get("person", ctx.actor.account.lower())
    signs = signing.role(me) == "Approver" and signing.has_passphrase(
        ctx.reader, ctx.actor.account
    )
    passphrase = ""
    if signs:
        passphrase = st.text_input(
            "Your signing passphrase; it is then in force at once", type="password"
        )
    elif not signing.approvers(ctx.reader):
        st.caption("It will wait for an approver. Nobody is named yet; see **Settings**.")
    else:
        st.caption("It will wait for an approver's signature.")
    if st.button(
        "Change limit" if before else "Set limit", disabled=ctx.blocked, help=ctx.why
    ) and ctx.save(
        "limit",
        lambda w: control.set_limit(
            w,
            chosen,
            unit,
            asset=asset,
            channel=channel,
            low=low,
            high=high,
            relative=bool(relative),
            source=source,
            effective=effective,
            reason=reason,
            passphrase=passphrase,
        ),
        "The limit was saved." if passphrase else "The limit was saved and waits for a signature.",
    ):
        st.rerun()
    if before:
        st.caption("Empty both numbers to end the limit.")
