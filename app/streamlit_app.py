"""Nasi Lemak Index: the web dashboard.

Run locally (PowerShell, from the project folder):
    .\\.venv\\Scripts\\streamlit.exe run app\\streamlit_app.py

Six pages, as tabs: Overview, Basket Builder, Festive Spikes, Store Types, East vs West, Forecast.
All numbers come from data/marts/ (rebuilt every night). Nothing here is typed in by hand: the
headline findings are recomputed from the tables each time, so they stay current.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import app_data as data

st.set_page_config(page_title="Nasi Lemak Index", page_icon="🍛", layout="wide")

# One colour scheme for every chart.
RED, GREEN, AMBER, TEAL, PURPLE, GREY = "#C8102E", "#2E7D32", "#E0A100", "#00838F", "#6A4C93", "#9E9E9E"
STORE_COLOURS = {
    "Hypermarket": TEAL,
    "Supermarket": GREEN,
    "Minimarket (pasar mini)": AMBER,
    "Sundry shop (kedai runcit)": PURPLE,
    "Wet market (pasar basah)": RED,
}
BASKET_COLOURS = {"Nasi Lemak": RED, "Student weekly": TEAL, "Family weekly": GREEN}
MAP_SCALE = [[0, "#F1F5EC"], [0.5, AMBER], [1, RED]]  # cheap (pale) to dear (red), map and state bars
FESTIVAL_SHORT = {"Hari Raya Aidilfitri": "Raya", "Chinese New Year": "CNY", "Deepavali": "Deepavali"}
CHART = dict(template="plotly_white", margin=dict(l=10, r=10, t=40, b=10))
PLOTLY_CONFIG = {"displayModeBar": False}  # no toolbar: cleaner, and kinder on phones

CAVEAT = (
    "PriceCatcher tracks the prices of specific items in specific shops for price surveillance. "
    "It is **not** a measure of inflation (that's DOSM's Consumer Price Index). "
    "\"Nasi Lemak Index\" is just the name of a basket."
)


def rm(x: float) -> str:
    return f"RM {x:,.2f}"


def pretty(name: str) -> str:
    """'LIMAU NIPIS' -> 'Limau Nipis' for headlines (tables keep the official names)."""
    return str(name).title()


def footer() -> None:
    st.divider()
    st.caption(
        "**Data:** PriceCatcher, Ministry of Domestic Trade and Cost of Living (KPDN) and the "
        "Department of Statistics Malaysia (DOSM), via [OpenDOSM](https://open.dosm.gov.my/data-catalogue/pricecatcher) "
        "and data.gov.my, licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). "
        "State boundaries: DOSM open data. Figures are medians backed by at least 3 shops; "
        "price outliers are excluded. Refreshed nightly. "
        "**Code:** [github.com/Faryaan-Khan/nasi-lemak-index](https://github.com/Faryaan-Khan/nasi-lemak-index) (MIT)."
    )


# =============================================================================================
# Page 1: Overview
# =============================================================================================

def headline_findings() -> list[str]:
    """The headline findings, recomputed from the insight tables (so they're never stale)."""
    out = []

    d = data.csv("insight_basket_district_quarter")
    nl = d[d["basket"] == "Nasi Lemak"].sort_values("basket_cost")
    if len(nl) > 1:
        lo, hi = nl.iloc[0], nl.iloc[-1]
        out.append(
            f"**Where you live matters.** The same Nasi Lemak basket costs {rm(lo.basket_cost)} in "
            f"{lo.district} ({lo.state}) and {rm(hi.basket_cost)} in {hi.district} ({hi.state}): "
            f"**{100 * (hi.basket_cost / lo.basket_cost - 1):.0f}% more** for the same items."
        )

    f = data.csv("insight_festive_rise")
    festive = f[(f["placebo_rise_pct"] < 0) & (f["years_up_5pct"] >= 0.75 * f["years"])]
    parts = []
    for festival in ["Hari Raya Aidilfitri", "Chinese New Year"]:
        top = festive[festive["festival"] == festival].nlargest(1, "avg_rise_pct")
        if not top.empty:
            t = top.iloc[0]
            parts.append(f"{pretty(t['item'])} **+{t.avg_rise_pct:.0f}%** before {FESTIVAL_SHORT[festival]}")
    if parts:
        out.append("**Festive spikes are real but narrow:** " + "; ".join(parts)
                   + ". Most items don't move at all.")

    s = data.csv("insight_storetype_premium")
    wet = s[(s["item_group"] == "All items") & (s["premise_type"] == "Pasar Basah")]
    if not wet.empty:
        out.append(
            f"**Wet markets aren't the cheap option.** Same item, same district, same month, they "
            f"charge about **{wet.iloc[0].median_premium_pct:+.0f}%** vs supermarkets."
        )

    e = data.csv("insight_east_west_item").merge(data.items()[["item_code", "item_category"]], on="item_code")
    sea = e[e["item_category"] == "BAHAN LAUT"]["east_gap_pct"].median()
    out.append(
        f"**East Malaysia pays more for most things** ({(e['east_gap_pct'] > 0).mean():.0%} of "
        f"{len(e)} items) **but less for seafood** (median {sea:+.0f}%)."
    )

    acc = data.csv("forecast_accuracy")
    best = acc[(acc["horizon"] == "1-8") & acc["is_best"]]
    simple = best["model"].isin(["naive", "seasonal_naive"]).sum()
    out.append(
        f"**Prices are sticky.** A simple rule beat or matched the statistical models for "
        f"{simple} of {len(best)} forecast items."
    )
    return out


def page_overview() -> None:
    cov = data.csv("coverage_monthly")
    full_months = cov[cov["days_with_data"] >= 20]
    latest = full_months.iloc[-1]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Prices analysed", f"{cov['rows'].sum() / 1e6:,.1f} M", help="Every daily shop price since Jan 2022")
    c2.metric("Shops surveyed", f"{latest['premises']:,}", help=f"In {latest.month}")
    c3.metric("Items tracked", f"{latest['items']:,}", help=f"In {latest.month}")
    c4.metric("Data up to", f"{pd.to_datetime(cov['last_date'].max()):%d %b %Y}".lstrip("0"))

    st.info(CAVEAT, icon="ℹ️")

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("What three baskets cost each week, Malaysia-wide")
        nat = data.csv("basket_cost_national_week")
        nat["week_start"] = pd.to_datetime(nat["week_start"])
        nat = nat[nat["week_start"] <= pd.Timestamp(data.latest_complete_week())]
        basket = st.radio("Basket", list(BASKET_COLOURS), horizontal=True, key="ov_basket")
        series = nat[nat["basket"] == basket]
        fig = px.line(series, x="week_start", y="basket_cost",
                      labels={"week_start": "", "basket_cost": "Basket cost (RM)"},
                      color_discrete_sequence=[BASKET_COLOURS[basket]])
        fig.update_traces(hovertemplate="Week of %{x|%d %b %Y}<br>RM %{y:.2f}<extra></extra>")
        cal = data.csv("festive_calendar", folder="reference")
        cal["date"] = pd.to_datetime(cal["date"])
        for row in cal[cal["date"].between(series["week_start"].min(), series["week_start"].max())].itertuples():
            fig.add_vline(x=row.date, line_width=1, line_dash="dot", line_color=GREY)
            fig.add_annotation(x=row.date, y=1, yref="paper", text=FESTIVAL_SHORT[row.festival],
                               showarrow=False, textangle=-90, font=dict(size=9, color=GREY), xanchor="right")
        fig.update_layout(height=380, **CHART)
        st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)
        first, last = series.iloc[0], series.iloc[-1]
        st.caption(
            f"{basket}: {rm(first.basket_cost)} in the week of {first.week_start:%d %b %Y}, "
            f"{rm(last.basket_cost)} in the week of {last.week_start:%d %b %Y}. Dotted lines are festivals. "
            "Quantities are illustrative; see the Basket Builder tab for what's in each basket."
        )
    with right:
        st.subheader("Headline findings")
        for finding in headline_findings():
            st.markdown(f"- {finding}")
        st.caption("Recomputed from the nightly tables every time the page loads. "
                   "Method notes are on each tab and in docs/insights.md.")


# =============================================================================================
# Page 2: Basket Builder
# =============================================================================================

def basket_editor() -> pd.DataFrame:
    """Let the visitor pick a preset basket and edit items and quantities. Returns the basket."""
    presets = data.csv("baskets", folder="reference")
    offered = data.recent_items()
    labels = offered["label"].tolist()
    code_of = dict(zip(offered["label"], offered["item_code"]))

    start = st.radio("Start from", ["Nasi Lemak", "Student weekly", "Family weekly", "Empty basket"],
                     horizontal=True, key="bb_preset")
    if start == "Empty basket":
        rows = pd.DataFrame({"Item": [None], "Quantity": [1.0], "What you get": [""]})
    else:
        p = presets[presets["basket"] == start].merge(data.items()[["item_code", "label"]], on="item_code")
        rows = pd.DataFrame({"Item": p["label"], "Quantity": p["quantity"].astype(float),
                             "What you get": p["what_you_get"].fillna("")})

    edited = st.data_editor(
        rows,
        key=f"bb_editor_{start}",  # a fresh editor per preset
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        column_config={
            "Item": st.column_config.SelectboxColumn(
                "Item (unit as priced)", options=labels, required=True, width="large",
                help="Every item priced in the last 13 weeks. Type to search (names are in Malay)."),
            "Quantity": st.column_config.NumberColumn(
                "Quantity of that unit", min_value=0.01, max_value=100.0, step=0.05, format="%.2f",
                help="e.g. 0.1 of a 10 kg rice bag = 1 kg"),
            "What you get": st.column_config.TextColumn("Note", disabled=False),
        },
    )
    basket = edited.dropna(subset=["Item"]).copy()
    basket = basket[basket["Quantity"].fillna(0) > 0]
    if basket["Item"].duplicated().any():
        st.warning("Some items are listed twice; their quantities have been added together.")
    basket = basket.groupby("Item", as_index=False, sort=False)["Quantity"].sum()
    basket["item_code"] = basket["Item"].map(code_of)
    return basket


def state_map(ranking: pd.DataFrame) -> go.Figure:
    geo = json.loads((data.REFERENCE / "malaysia_states.geojson").read_text(encoding="utf-8"))
    all_states = [f["properties"]["state"] for f in geo["features"]]
    fig = go.Figure()
    # Grey base layer, so states without a full basket still show (as "not priced").
    fig.add_trace(go.Choropleth(
        geojson=geo, featureidkey="properties.state", locations=all_states, z=[0] * len(all_states),
        colorscale=[[0, "#E6E6E6"], [1, "#E6E6E6"]], showscale=False, marker_line_color="white",
        hovertemplate="%{location}<br>Not every item is priced here<extra></extra>"))
    fig.add_trace(go.Choropleth(
        geojson=geo, featureidkey="properties.state", locations=ranking["state"], z=ranking["basket_cost"],
        colorscale=MAP_SCALE, marker_line_color="white",
        colorbar=dict(title="RM", thickness=12),
        customdata=ranking[["rank", "pct_above_cheapest"]],
        hovertemplate="<b>%{location}</b><br>RM %{z:.2f}<br>Rank %{customdata[0]}, "
                      "+%{customdata[1]:.1f}% vs cheapest<extra></extra>"))
    # Fixed frame showing both Peninsular and East Malaysia (Borneo).
    fig.update_geos(visible=False, lonaxis_range=[99.6, 119.4], lataxis_range=[0.8, 7.4],
                    projection_type="mercator")
    fig.update_layout(height=330, **{**CHART, "margin": dict(l=0, r=0, t=0, b=0)})
    return fig


def ranking_bar(ranking: pd.DataFrame, label_col: str, n: int) -> go.Figure:
    """Cheapest n (green) and dearest n (red) places as one horizontal bar chart.
    When every place fits, bars are shaded on the same scale as the map instead."""
    if len(ranking) <= 2 * n:
        show = ranking.iloc[::-1]  # cheapest at the top
        marker = dict(color=show["basket_cost"], colorscale=MAP_SCALE, line=dict(color=GREY, width=0.5))
    else:
        show = pd.concat([ranking.head(n), ranking.tail(n)]).iloc[::-1]
        marker = dict(color=[GREEN if r <= n else RED for r in show["rank"]])
    fig = go.Figure(go.Bar(
        x=show["basket_cost"], y=show[label_col], orientation="h", marker=marker,
        text=[rm(v) for v in show["basket_cost"]], textposition="outside", cliponaxis=False,
        customdata=show[["rank", "pct_above_cheapest"]],
        hovertemplate="%{y}<br>RM %{x:.2f} (rank %{customdata[0]}, +%{customdata[1]:.1f}%)<extra></extra>"))
    low = show["basket_cost"].min()
    fig.update_xaxes(range=[low * 0.9, show["basket_cost"].max() * 1.08], title="Basket cost (RM)")
    fig.update_layout(height=max(300, 26 * len(show)), **CHART)
    return fig


def page_basket_builder() -> None:
    st.subheader("Build a basket and see where in Malaysia it's cheapest")
    st.caption(
        "Each item's price in a place is the median of its weekly median prices over the period "
        "(it needs enough weeks with a price). A place only gets a basket cost when **every** item "
        "is priced there. Preset quantities are illustrative."
    )
    editor_col, settings_col = st.columns([3, 1], gap="large")
    with editor_col:
        basket = basket_editor()
    with settings_col:
        weeks = st.select_slider("Period (complete weeks)", options=[4, 13, 26], value=13, key="bb_weeks")
        last = data.latest_complete_week()
        first = last - timedelta(weeks=weeks - 1)
        st.caption(f"Weeks of {first:%d %b} to {last:%d %b %Y}")
        region = st.radio("Region", ["All Malaysia", "Peninsular Malaysia", "East Malaysia"], key="bb_region")

    if basket.empty:
        st.info("Add at least one item to the basket.")
        return

    codes, qty = tuple(int(c) for c in basket["item_code"]), tuple(basket["Quantity"])
    states = data.basket_costs("state", codes, qty, weeks)
    districts = data.basket_costs("district", codes, qty, weeks)
    if region != "All Malaysia":
        states = states[states["region"] == region]
        districts = districts[districts["region"] == region]
    if districts.empty and states.empty:
        st.warning(f"No {'place' if region == 'All Malaysia' else region + ' district'} prices every "
                   "item in this basket over this period. These items are the hardest to find:")
        cov = data.item_coverage(codes, weeks)
        if region != "All Malaysia":  # rank by availability in the region being looked at
            col = "east_districts" if region == "East Malaysia" else "peninsular_districts"
            cov = cov.sort_values(col)
        cov.insert(0, "Item", cov["item_code"].map(data.item_label))
        st.dataframe(cov.drop(columns="item_code").head(5), hide_index=True,
                     column_config={"peninsular_districts": "Peninsular districts selling it",
                                    "east_districts": "East Malaysia districts selling it"})
        st.caption("Remove or swap those items (e.g. a local rice brand for Sabah and Sarawak), "
                   "or choose a longer period.")
        return

    total_districts = len(data.csv("dim_district"))
    if not districts.empty:
        d_rank = data.basket_ranking(districts, "district")
        d_rank["place"] = d_rank["district"] + ", " + d_rank["state"]
        lo, hi = d_rank.iloc[0], d_rank.iloc[-1]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Cheapest district", rm(lo.basket_cost), lo.place, delta_color="off", delta_arrow="off")
        m2.metric("Dearest district", rm(hi.basket_cost), hi.place, delta_color="off", delta_arrow="off")
        m3.metric("Gap", rm(hi.basket_cost - lo.basket_cost), f"{hi.pct_above_cheapest:.1f}% more",
                  delta_color="inverse")
        m4.metric("Districts with every item", f"{len(d_rank)} of {total_districts}")

    map_col, state_col = st.columns([3, 2], gap="large")
    if not states.empty:
        s_rank = data.basket_ranking(states, "state")
        with map_col:
            st.markdown("**By state** (grey = not every item is sold there)")
            st.plotly_chart(state_map(s_rank), width="stretch", config=PLOTLY_CONFIG)
        with state_col:
            st.markdown(f"**State ranking** ({len(s_rank)} of 16 states price every item)")
            st.plotly_chart(ranking_bar(s_rank, "state", n=8), width="stretch", config=PLOTLY_CONFIG)
    else:
        map_col.info("No state prices every item; see the district ranking below.")

    if districts.empty:
        st.info("No district prices every item over this period.")
        return

    st.markdown("**District ranking: the 10 cheapest (green) and 10 dearest (red)**")
    st.plotly_chart(ranking_bar(d_rank, "place", n=10), width="stretch", config=PLOTLY_CONFIG)
    st.caption("Kuala Lumpur appears by area (e.g. Segambut, Cheras), as in the government data.")

    st.markdown("**Compare two districts item by item**")
    a_col, b_col = st.columns(2)
    places = d_rank["place"].tolist()
    a = a_col.selectbox("District A", places, index=0, key="bb_a")
    b = b_col.selectbox("District B", places, index=len(places) - 1, key="bb_b")
    districts["place"] = districts["district"] + ", " + districts["state"]
    side = (districts[districts["place"] == a][["item_code", "quantity", "price", "line_cost"]]
            .merge(districts[districts["place"] == b][["item_code", "price", "line_cost"]],
                   on="item_code", suffixes=(" A", " B")))
    side.insert(0, "Item", side["item_code"].map(data.item_label))
    side["Difference (RM)"] = (side["line_cost B"] - side["line_cost A"]).round(2)
    side = side.drop(columns="item_code").sort_values("Difference (RM)", ascending=False)
    st.dataframe(
        side.rename(columns={"quantity": "Qty", "price A": "Unit price A", "line_cost A": "Cost A",
                             "price B": "Unit price B", "line_cost B": "Cost B"}),
        hide_index=True, width="stretch",
        column_config={c: st.column_config.NumberColumn(format="RM %.2f")
                       for c in ["Unit price A", "Cost A", "Unit price B", "Cost B", "Difference (RM)"]},
    )

    with st.expander("Full district table"):
        st.dataframe(
            d_rank[["rank", "district", "state", "region", "basket_cost", "rm_above_cheapest",
                    "pct_above_cheapest", "min_shops"]],
            hide_index=True, width="stretch",
            column_config={"basket_cost": st.column_config.NumberColumn("Basket cost", format="RM %.2f"),
                           "rm_above_cheapest": st.column_config.NumberColumn("Above cheapest", format="RM %.2f"),
                           "pct_above_cheapest": st.column_config.NumberColumn("% above", format="%.1f%%"),
                           "min_shops": st.column_config.NumberColumn("Fewest shops behind an item")})


# =============================================================================================
# Page 3: Festive Spikes
# =============================================================================================

def page_festive() -> None:
    st.subheader("Which items spike before Hari Raya, Chinese New Year and Deepavali?")
    st.caption(
        "Rise = average national median price in the 3 weeks up to the festival vs the item's own "
        "median 9 to 12 weeks before. **Placebo** = the same calculation 13 weeks after the festival, "
        "when nothing is celebrated: an item that rises just as much then is seasonal, not festive. "
        "Items seen in 3+ festival years with 100+ shops every week."
    )
    rise = data.csv("insight_festive_rise")
    c1, c2, c3 = st.columns([2, 2, 1])
    festival = c1.radio("Festival", list(FESTIVAL_SHORT), horizontal=True, key="fs_festival")
    only_festive = c2.toggle("Hide items that also rise in the placebo window", value=True, key="fs_only")
    top_n = c3.number_input("Show top", 5, 30, 12, key="fs_n")

    f = rise[rise["festival"] == festival].copy()
    if only_festive:
        f = f[f["placebo_rise_pct"] < f["avg_rise_pct"] / 2]
    f = f.nlargest(int(top_n), "avg_rise_pct").iloc[::-1]
    f["label"] = f["item"].map(pretty) + " (" + f["unit"] + ")"

    years_total = rise[rise["festival"] == festival]["years"].max()
    st.markdown(f"**Typical item before {festival}: "
                f"{rise[rise['festival'] == festival]['avg_rise_pct'].median():+.1f}%.** "
                f"Only {(rise[(rise['festival'] == festival)]['avg_rise_pct'] >= 5).sum()} of "
                f"{(rise['festival'] == festival).sum()} items rise 5% or more on average.")

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=f["avg_rise_pct"], y=f["label"], orientation="h", name="Rise before festival", marker_color=RED,
        customdata=f[["years_up_5pct", "years", "median_peak_week"]],
        hovertemplate="%{y}<br>Avg rise %{x:+.1f}%<br>Up 5%+ in %{customdata[0]} of %{customdata[1]} years"
                      "<br>Peak week %{customdata[2]} (0 = festival week)<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=f["placebo_rise_pct"], y=f["label"], mode="markers", name="Placebo (13 weeks later)",
        marker=dict(symbol="diamond", size=10, color=GREY),
        hovertemplate="%{y}<br>Placebo %{x:+.1f}%<extra></extra>"))
    fig.add_vline(x=0, line_color="black", line_width=1)
    fig.update_layout(height=max(320, 30 * len(f)), xaxis_title="% change", legend=dict(orientation="h", y=1.08),
                      **CHART)
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)
    st.caption(f"Up to {years_total} festivals since 2022 is a small sample; CNY also falls in the monsoon.")

    st.markdown("**Look at one item, year by year**")
    window = data.csv("festive_window")
    window = window[window["festival"] == festival]
    choices = f.iloc[::-1]["item_code"].tolist() + sorted(set(window["item_code"]) - set(f["item_code"]))
    item = st.selectbox("Item", choices, format_func=data.item_label, key="fs_item")
    w = window[window["item_code"] == item].sort_values(["year", "week_offset"])
    fig2 = px.line(w, x="week_offset", y="price_index", color=w["year"].astype(str), markers=True,
                   labels={"week_offset": "Weeks from festival (0 = festival week)",
                           "price_index": "Price index (weeks -12 to -9 = 100)", "color": "Year"},
                   custom_data=["median_price", "n_shops"],
                   color_discrete_sequence=[GREY, TEAL, PURPLE, AMBER, RED, GREEN])
    fig2.update_traces(hovertemplate="Week %{x}: index %{y:.1f}<br>RM %{customdata[0]:.2f}, "
                                     "%{customdata[1]} shops<extra></extra>")
    fig2.add_hline(y=100, line_dash="dot", line_color=GREY)
    fig2.add_vline(x=0, line_color="black", line_width=1)
    fig2.update_layout(height=380, **CHART)
    st.plotly_chart(fig2, width="stretch", config=PLOTLY_CONFIG)


# =============================================================================================
# Page 4: Store-Type Premium
# =============================================================================================

def page_store_types() -> None:
    st.subheader("Which store types charge more for the same item?")
    st.caption(
        "Like-for-like: each store type is compared with supermarkets for the **same item, in the "
        "same district, in the same month**. Typical premium = the middle of all those comparisons. "
        "Same item code doesn't guarantee the same freshness or pack quality."
    )
    p = data.csv("insight_storetype_premium")
    p["store_type"] = p["premise_type"].map(data.STORE_TYPES)
    p["group"] = p["item_group"].map(data.ITEM_GROUPS).fillna(p["item_group"])

    allp = p[p["item_group"] == "All items"].set_index("store_type")
    cols = st.columns(len(allp))
    for col, (name, row) in zip(cols, allp.sort_values("median_premium_pct").iterrows()):
        col.metric(name, f"{row.median_premium_pct:+.1f}%", f"dearer in {row.pct_pairs_dearer:.0f}% of pairs",
                   delta_color="off", delta_arrow="off", help=f"{row.pairs:,} comparisons, {row['items']} items, {row.districts} districts")

    fig = px.scatter(p, x="median_premium_pct", y="group", color="store_type", size="pairs", size_max=22,
                     color_discrete_map=STORE_COLOURS,
                     category_orders={"group": list(data.ITEM_GROUPS.values())},
                     custom_data=["pairs", "pct_pairs_dearer"],
                     labels={"median_premium_pct": "Typical price vs supermarket (%)", "group": "",
                             "store_type": "Store type"})
    fig.update_traces(hovertemplate="%{y}: %{x:+.1f}%<br>%{customdata[0]:,} comparisons, "
                                    "dearer in %{customdata[1]:.0f}%<extra></extra>")
    fig.add_vline(x=0, line_color=GREEN, annotation_text="Supermarket price", annotation_position="bottom right")
    fig.update_layout(height=440, legend=dict(orientation="h", y=1.12, title=""), **CHART)
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)
    months = pd.to_datetime(pd.concat([p["first_month"], p["last_month"]]))
    st.caption(f"Months {months.min():%b %Y} to {months.max():%b %Y}. Bigger dots = more comparisons.")

    st.markdown("**Check it yourself: one item in one district, by store type**")
    dims = data.csv("dim_district")
    c1, c2, c3 = st.columns([1, 1, 2])
    state = c1.selectbox("State", sorted(dims["state"].unique()),
                         index=sorted(dims["state"].unique()).index("Selangor"), key="st_state")
    in_state = dims[dims["state"] == state].sort_values("district")
    busiest = int(in_state["shops"].values.argmax())  # start on the district with the most shops
    district = c2.selectbox("District", in_state["district"].tolist(), index=busiest, key="st_district")
    options = data.storetype_items(state, district)
    if options.empty:
        st.info("This district doesn't have the same item priced in two store types.")
        return
    item = c3.selectbox("Item", options["item_code"].tolist(), format_func=data.item_label, key="st_item")
    prices = data.storetype_prices(item, state, district)
    fig2 = px.line(prices, x="month", y="median_price", color="store_type", markers=True,
                   color_discrete_map=STORE_COLOURS, custom_data=["n_shops"],
                   labels={"month": "", "median_price": "Median price (RM)", "store_type": "Store type"})
    fig2.update_traces(hovertemplate="%{x|%b %Y}: RM %{y:.2f} (%{customdata[0]} shops)<extra></extra>")
    fig2.update_layout(height=360, **CHART)
    st.plotly_chart(fig2, width="stretch", config=PLOTLY_CONFIG)


# =============================================================================================
# Page 5: East vs West
# =============================================================================================

def page_east_west() -> None:
    st.subheader("Is East Malaysia more expensive?")
    st.caption(
        "Same items in both regions over the last 13 complete weeks. Each region's price is the median "
        "of its state medians (East = Sabah, Sarawak, Labuan). Items sold in 2+ East and 8+ Peninsular states."
    )
    e = data.csv("insight_east_west_item").merge(data.items()[["item_code", "group", "item_category"]], on="item_code")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Items compared", len(e))
    m2.metric("Dearer in the East", f"{(e['east_gap_pct'] > 0).mean():.0%}")
    m3.metric("Typical gap", f"{e['east_gap_pct'].median():+.1f}%")
    m4.metric("Seafood", f"{e[e['item_category'] == 'BAHAN LAUT']['east_gap_pct'].median():+.0f}%",
              help="Median gap for fish and seafood items")

    c1, c2 = st.columns([3, 1])
    groups = c1.multiselect("Item groups", sorted(e["group"].unique()), default=sorted(e["group"].unique()),
                            key="ew_groups")
    n = c2.slider("Items each side", 5, 25, 12, key="ew_n")
    sub = e[e["group"].isin(groups)]
    show = pd.concat([sub.nsmallest(n, "east_gap_pct"), sub.nlargest(n, "east_gap_pct")]).drop_duplicates("item_code")
    show = show.sort_values("east_gap_pct")
    show["label"] = show["item"].map(pretty) + " (" + show["unit"] + ")"
    fig = go.Figure(go.Bar(
        x=show["east_gap_pct"], y=show["label"], orientation="h",
        marker_color=[TEAL if v < 0 else RED for v in show["east_gap_pct"]],
        customdata=show[["east_price", "peninsular_price", "group"]],
        hovertemplate="%{y}<br>East RM %{customdata[0]:.2f} vs Peninsular RM %{customdata[1]:.2f}"
                      "<br>%{x:+.1f}% (%{customdata[2]})<extra></extra>"))
    fig.add_vline(x=0, line_color="black", line_width=1)
    fig.update_layout(height=max(360, 24 * len(show)), xaxis_title="East Malaysia vs Peninsular (%)", **CHART)
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)
    st.caption("Teal = cheaper in East Malaysia, red = dearer. Price-controlled goods (sugar, cooking oil) cost the same.")


# =============================================================================================
# Page 6: Forecast
# =============================================================================================

MODEL_NAMES = {"naive": "Same as this week (naive)", "seasonal_naive": "Same week last year (seasonal naive)",
               "ets": "ETS (exponential smoothing)", "holt_winters": "Holt-Winters (with yearly season)"}


def page_forecast() -> None:
    st.subheader("What happens next? 8-week price forecasts")
    st.caption(
        "National weekly median price. Each method was backtested by pretending it was each of the last "
        "52 weeks, forecasting 8 weeks ahead and comparing with what happened. Error = MAPE (average % off). "
        "The shaded band is an 80% range taken from each method's own past errors."
    )
    fc = data.csv("forecast_item_week")
    fc["week_start"] = pd.to_datetime(fc["week_start"])
    acc = data.csv("forecast_accuracy")

    c1, c2 = st.columns([1, 1])
    item = c1.selectbox("Item", fc["item"].unique().tolist(), key="fc_item")
    f_item = fc[fc["item"] == item]
    best_rows = f_item[(f_item["kind"] == "forecast") & (f_item["is_best"] == True)]["model"]  # noqa: E712
    best = best_rows.iloc[0] if not best_rows.empty else "naive"
    models = list(MODEL_NAMES)
    model = c2.selectbox("Method", models, index=models.index(best),
                         format_func=lambda m: MODEL_NAMES[m] + ("  ✓ best" if m == best else ""), key="fc_model")

    actual = f_item[f_item["kind"] == "actual"]
    pred = f_item[(f_item["kind"] == "forecast") & (f_item["model"] == model)]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=pd.concat([pred["week_start"], pred["week_start"][::-1]]),
                             y=pd.concat([pred["high_80"], pred["low_80"][::-1]]),
                             fill="toself", fillcolor="rgba(200,16,46,0.15)", mode="lines", line=dict(width=0),
                             name="80% range", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=actual["week_start"], y=actual["price"], name="Actual", line=dict(color="#1F2A1F"),
                             hovertemplate="%{x|%d %b %Y}: RM %{y:.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=pred["week_start"], y=pred["price"], name="Forecast",
                             line=dict(color=RED, dash="dash"),
                             customdata=pred[["low_80", "high_80"]],
                             hovertemplate="%{x|%d %b %Y}: RM %{y:.2f}<br>80%: RM %{customdata[0]:.2f}"
                                           " to %{customdata[1]:.2f}<extra></extra>"))
    fig.update_layout(height=400, yaxis_title="RM", legend=dict(orientation="h", y=1.1), **CHART)
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)

    a = acc[acc["item"] == item]
    overall = a[a["horizon"] == "1-8"].copy()
    overall["Method"] = overall["model"].map(MODEL_NAMES)
    by_h = a[a["horizon"] != "1-8"].copy()
    by_h["horizon"] = by_h["horizon"].astype(int)
    by_h["Method"] = by_h["model"].map(MODEL_NAMES)

    t_col, h_col = st.columns([2, 3], gap="large")
    with t_col:
        st.markdown("**Backtest error, average over 1 to 8 weeks ahead**")
        st.dataframe(overall.sort_values("mape")[["Method", "mape", "is_best"]], hide_index=True,
                     width="stretch",
                     column_config={"mape": st.column_config.NumberColumn("Error (MAPE)", format="%.2f%%"),
                                    "is_best": st.column_config.CheckboxColumn("Best")})
        ets = overall.set_index("model")["mape"]
        simple_best = min(ets.get("naive", 99), ets.get("seasonal_naive", 99))
        verdict = ("The statistical model (ETS) did **not** beat the simple rules for this item."
                   if ets.get("ets", 99) >= simple_best - 0.005 else
                   "Here ETS beat the simple rules.")
        st.markdown(verdict)
    with h_col:
        st.markdown("**Error by how far ahead**")
        fig2 = px.line(by_h.sort_values("horizon"), x="horizon", y="mape", color="Method", markers=True,
                       labels={"horizon": "Weeks ahead", "mape": "Error (MAPE, %)"},
                       color_discrete_sequence=[GREY, TEAL, AMBER, PURPLE])
        fig2.update_layout(height=300, legend=dict(orientation="h", y=-0.3, title=""), **CHART)
        st.plotly_chart(fig2, width="stretch", config=PLOTLY_CONFIG)


# =============================================================================================
# Layout
# =============================================================================================

with st.sidebar:
    st.markdown("## 🍛 Nasi Lemak Index")
    st.markdown("Malaysia's grocery prices, decoded, from the government's own PriceCatcher data: "
                "130M+ daily shop prices since January 2022, refreshed every night.")
    st.caption(CAVEAT)
    st.markdown("[Source code and method notes](https://github.com/Faryaan-Khan/nasi-lemak-index)")
    st.caption(f"Latest complete week: {data.latest_complete_week():%d %b %Y}")

st.title("🍛 Nasi Lemak Index")
st.markdown("**Where is your grocery basket cheapest, what spikes before the festivals, and who charges more?**")

tabs = st.tabs(["Overview", "Basket Builder", "Festive Spikes", "Store Types", "East vs West", "Forecast"])
pages = [page_overview, page_basket_builder, page_festive, page_store_types, page_east_west, page_forecast]
for tab, page in zip(tabs, pages):
    with tab:
        # A fragment re-runs only its own tab when you click something in it, so the app stays fast.
        st.fragment(page)()

footer()
