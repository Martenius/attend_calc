"""Streamlit web frontend for attendance calculation.

This app reads a CSV with columns ``datetime,direction`` (datetime format
``dd.MM.yyyy HH:mm``) and computes daily gross/away/net/extra times. It is
designed to run on Streamlit Share (share.streamlit.io) and uses `pandas` and
`streamlit` for UI and data handling.
"""

from __future__ import annotations

import datetime
import io
import re
from typing import Dict, List, Tuple

import pandas as pd
import streamlit as st


def format_timedelta(td: datetime.timedelta) -> str:
    total_seconds = int(td.total_seconds())
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    return f"{hours}h {minutes}m"


def format_row(date_obj, td, away, net, gap, net_after):
    date_s = date_obj.isoformat() if hasattr(date_obj, 'isoformat') else str(date_obj)
    return f"{date_s:<10}  {format_timedelta(td):>9}  {format_timedelta(away):>9}  {format_timedelta(net):>9}  {format_timedelta(gap):>9}  {format_timedelta(net_after):>10}"


def compute_from_df(df: pd.DataFrame) -> Tuple[List[str], str]:
    # normalize
    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["datetime"], format="%d.%m.%Y %H:%M", dayfirst=True, errors="coerce")
    if df["timestamp"].isna().any():
        st.warning("Some rows had malformed datetimes and were skipped.")
    df = df.dropna(subset=["timestamp"])  # drop malformed
    df["direction"] = df["direction"].astype(str).str.strip().str.lower()

    # group by date
    rows: List[str] = []
    per_day: Dict[datetime.date, datetime.timedelta] = {}
    per_day_away: Dict[datetime.date, datetime.timedelta] = {}
    per_day_net: Dict[datetime.date, datetime.timedelta] = {}
    per_day_gap: Dict[datetime.date, datetime.timedelta] = {}
    per_day_net_after: Dict[datetime.date, datetime.timedelta] = {}
    per_day_extra: Dict[datetime.date, datetime.timedelta] = {}

    for day, group in df.sort_values("timestamp").groupby(df["timestamp"].dt.date):
        items = group.sort_values("timestamp").to_dict("records")
        arrivals = [i for i in items if re.match(r"^(p|př)", i["direction"])]
        exits = [i for i in items if re.match(r"^o", i["direction"])]
        if not arrivals or not exits:
            continue
        first_arrival = arrivals[0]["timestamp"]
        last_exit = exits[-1]["timestamp"]

        work = datetime.timedelta(0)
        current_start = None
        for rec in items:
            if re.match(r"^(p|př)", rec["direction"]):
                if current_start is not None:
                    st.warning(f"arrival at {current_start} without matching departure")
                current_start = rec["timestamp"]
            elif re.match(r"^o", rec["direction"]):
                if current_start is None:
                    st.warning(f"departure at {rec['timestamp']} without previous arrival")
                    continue
                work += rec["timestamp"] - current_start
                current_start = None
        if current_start is not None:
            st.warning(f"day {day.isoformat()} ended with open arrival at {current_start}, ignoring it")

        span = last_exit - first_arrival
        per_day[day] = span
        away = span - work
        if away < datetime.timedelta(0):
            away = datetime.timedelta(0)
        per_day_away[day] = away

        net = span - away
        per_day_net[day] = net

        min_pause = datetime.timedelta(minutes=30)
        gap = min_pause - away if away < min_pause else datetime.timedelta(0)
        per_day_gap[day] = gap

        net_after = net - gap
        per_day_net_after[day] = net_after

        threshold = datetime.timedelta(hours=8)
        extra = net_after - threshold if net_after > threshold else datetime.timedelta(0)
        per_day_extra[day] = extra

    # prepare text lines identical in spirit to calculate.py
    lines = []
    lines.append(f"{'Date':<10}  {'Gross time':>9}  {'Away time':>9}  {'Net time':>9}  {'Gap time':>9}  {'Net after':>10}")
    grand_work = datetime.timedelta(0)
    grand_away = datetime.timedelta(0)
    grand_net = datetime.timedelta(0)
    grand_gap = datetime.timedelta(0)
    grand_net_after = datetime.timedelta(0)

    keys = sorted(set(per_day) | set(per_day_away) | set(per_day_net) | set(per_day_gap) | set(per_day_net_after))
    for key in keys:
        td = per_day.get(key, datetime.timedelta(0))
        away = per_day_away.get(key, datetime.timedelta(0))
        net = per_day_net.get(key, datetime.timedelta(0))
        gap = per_day_gap.get(key, datetime.timedelta(0))
        net_after = per_day_net_after.get(key, datetime.timedelta(0))
        lines.append(format_row(key, td, away, net, gap, net_after))
        grand_work += td
        grand_away += away
        grand_net += net
        grand_gap += gap
        grand_net_after += net_after

    grand_extra = sum(per_day_extra.values(), datetime.timedelta(0))
    lines.append(f"{'Extra work:':<10}  {format_timedelta(grand_extra):>9}")
    lines.append("---")
    lines.append(f"{'Totals':<10}  {format_timedelta(grand_work):>9}  {format_timedelta(grand_away):>9}  {format_timedelta(grand_net):>9}  {format_timedelta(grand_gap):>9}  {format_timedelta(grand_net_after):>10}")

    return lines, "\n".join(lines)


def main() -> None:
    st.title("Attendance / Work Time Calculator")
    st.markdown("Upload a CSV with columns `datetime,direction` (format: dd.MM.yyyy HH:mm).")

    uploaded = st.file_uploader("CSV file", type=["csv"])
    use_example = st.checkbox("Use repository example `test.csv` if present")

    df = None
    if uploaded is not None:
        try:
            df = pd.read_csv(uploaded)
        except Exception as e:
            st.error(f"Could not read uploaded CSV: {e}")
            return
    elif use_example:
        try:
            df = pd.read_csv("test.csv")
        except Exception:
            st.error("No example `test.csv` found in the app repository.")
            return
    else:
        st.info("Please upload a CSV or enable the example checkbox.")
        return

    # optional date filters
    col_dt = pd.to_datetime(df.get("datetime"), format="%d.%m.%Y %H:%M", errors="coerce")
    min_date = col_dt.min().date() if not col_dt.isna().all() else None
    max_date = col_dt.max().date() if not col_dt.isna().all() else None
    start, end = None, None
    if min_date and max_date:
        start = st.date_input("Start date (inclusive)", value=min_date, min_value=min_date, max_value=max_date)
        end = st.date_input("End date (inclusive)", value=max_date, min_value=min_date, max_value=max_date)

    # apply filters
    if start or end:
        s = start or min_date
        e = end or max_date
        mask = pd.to_datetime(df["datetime"], format="%d.%m.%Y %H:%M", errors="coerce").dt.date.between(s, e)
        df = df.loc[mask]

    # compute
    lines, text = compute_from_df(df)

    st.subheader("Report")
    for line in lines:
        st.text(line)

    # download
    base = "report"
    filename = st.text_input("Download filename", value=f"{base}_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
    st.download_button("Download report", data=text, file_name=filename, mime="text/plain")


if __name__ == "__main__":
    main()
