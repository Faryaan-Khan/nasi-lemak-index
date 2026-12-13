"""Nasi Lemak Index: the web dashboard.

Run locally (PowerShell, from the project folder):
    .\\.venv\\Scripts\\streamlit.exe run app\\streamlit_app.py

Six pages, as tabs: Overview, Basket Builder, Festive Spikes, Store Types, East vs West, Forecast.
All numbers come from data/marts/ (rebuilt every night). Nothing here is typed in by hand: the
headline findings are recomputed from the tables each time, so they stay current.
"""

from __future__ import annotations

import html
import json
import re
from datetime import timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

import app_data as data

st.set_page_config(page_title="Nasi Lemak Index", page_icon="🍛", layout="wide",
                   initial_sidebar_state="collapsed")

# Page styling (cards, glass buttons, the pill navigation) lives in style.css next to this file;
# the colours and font are in .streamlit/config.toml.
st.html(Path(__file__).parent / "style.css")

# Phones get a few layout changes (shorter labels, fewer bars, charts that don't hijack scrolling).
# The browser says what it is in the User-Agent header; phone browsers include "Mobi" (iPhone and
# Android phones do, tablets and desktops don't). Desktop rendering is unchanged.
IS_PHONE = bool(re.search(r"Mobi|iPhone", st.context.headers.get("User-Agent", "") or ""))

# Switching pages from a tab or a button keeps your scroll position, so from halfway down a page
# you'd land halfway down the next one and it looks like nothing happened. This small script
# scrolls back to the top whenever the page changes. (st.html runs it in the page itself.)
st.html("""<script>
if (!window.nliScrollFix) {
  window.nliScrollFix = true;
  document.addEventListener("click", function (e) {
    if (e.target.closest('[data-testid="stTab"], .st-key-hero_ctas button')) {
      var toTop = function () {
        var main = document.querySelector('[data-testid="stMain"]');
        if (main) main.scrollTop = 0;
        window.scrollTo(0, 0);
      };
      // again a few times while the new page is drawn, as drawing can move the scroll position
      toTop(); [150, 500, 1200].forEach(function (ms) { setTimeout(toTop, ms); });
    }
  }, true);
}
</script>""", unsafe_allow_javascript=True)

# One "nasi lemak" colour scheme for every chart, muted so it's easy on the eyes:
# banana leaf green (main accent), sambal red, egg yolk, kacang (peanut) brown, timun (cucumber)
# green, and a dark leaf-charcoal ink. Green always means cheaper, sambal always means dearer.
LEAF, SAMBAL, EGG, KACANG, TIMUN, INK, GREY = (
    "#3D7A57", "#C4553D", "#E0A43A", "#A97C50", "#8DBB96", "#22302A", "#A3ABA4")
STORE_COLOURS = {
    "Supermarket": INK,
    "Hypermarket": LEAF,
    "Minimarket (pasar mini)": EGG,
    "Sundry shop (kedai runcit)": KACANG,
    "Wet market (pasar basah)": SAMBAL,
}
BASKET_COLOURS = {"Nasi Lemak": LEAF, "Student weekly": EGG, "Family weekly": SAMBAL}
CHEAP, DEAR = LEAF, SAMBAL
MAP_SCALE = [[0, "#F3EEDC"], [0.5, "#E8C27A"], [1, "#C4553D"]]  # cheap (rice) to dear (sambal)
FESTIVAL_SHORT = {"Hari Raya Aidilfitri": "Raya", "Chinese New Year": "CNY", "Deepavali": "Deepavali"}
PLOTLY_CONFIG = {"displayModeBar": False}  # no toolbar: cleaner, and kinder on phones
if IS_PHONE:
    # A finger dragging across a chart should scroll the page, not zoom the chart.
    PLOTLY_CONFIG = {**PLOTLY_CONFIG, "scrollZoom": False, "doubleClick": False}

# A Plotly template that matches the page: Geist font, hairline grid, no chart background.
pio.templates["nli"] = go.layout.Template(pio.templates["plotly_white"])
pio.templates["nli"].layout.update(
    font=dict(family="Geist, Inter, system-ui, sans-serif", size=13, color="#3E4A43"),
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    colorway=[LEAF, SAMBAL, EGG, KACANG, TIMUN, INK, GREY],
    xaxis=dict(gridcolor="#EFEAE0", linecolor="#E3DCCD", zerolinecolor="#E3DCCD", tickcolor="#E3DCCD"),
    yaxis=dict(gridcolor="#EFEAE0", linecolor="#E3DCCD", zerolinecolor="#E3DCCD", tickcolor="#E3DCCD"),
    hoverlabel=dict(bgcolor="#FFFDF8", bordercolor="#E3DCCD", font=dict(color="#22302A")),
    legend=dict(bgcolor="rgba(0,0,0,0)"),
)
# The phone version: same look, slightly smaller text, and charts that can't be zoomed or dragged
# (tapping a bar or point still shows its numbers).
pio.templates["nli_phone"] = go.layout.Template(pio.templates["nli"])
pio.templates["nli_phone"].layout.update(
    font=dict(size=12), dragmode=False,
    xaxis=dict(fixedrange=True, automargin=True), yaxis=dict(fixedrange=True, automargin=True),
)
CHART = dict(template="nli_phone" if IS_PHONE else "nli",
             margin=dict(l=4, r=8, t=36, b=8) if IS_PHONE else dict(l=10, r=10, t=40, b=10))

CAVEAT = (
    "PriceCatcher tracks the prices of specific items in specific shops for price surveillance. "
    "It is <b>not</b> a measure of inflation (that's DOSM's Consumer Price Index). "
    "\"Nasi Lemak Index\" is just the name of a basket."
)
PAGES = ["Overview", "Basket Builder", "Festive Spikes", "Store Types", "East vs West", "Forecast"]
REPO = "https://github.com/Faryaan-Khan/nasi-lemak-index"


def rm(x: float) -> str:
    return f"RM {x:,.2f}"


LABEL_CHARS = 20 if IS_PHONE else 30  # longest item name on a chart axis before it's cut


def short(text: str, n: int = LABEL_CHARS) -> str:
    """Cut long item names for chart axes (the full name stays in the hover box)."""
    text = str(text)
    return text if len(text) <= n else text[: n - 1].rstrip(" (/,-") + "…"


def short_labels(full: pd.Series, n: int = LABEL_CHARS) -> pd.Series:
    """Shortened axis labels; any that would clash after cutting keep their full name."""
    cut = full.map(lambda t: short(t, n))
    return cut.where(~cut.duplicated(keep=False), full)


def pretty(name: str) -> str:
    """'LIMAU NIPIS' -> 'Limau Nipis' for headlines (tables keep the official names)."""
    return str(name).title()


def md_to_html(text: str) -> str:
    """Escape text for HTML, keeping **bold** (used inside the hand-styled HTML blocks)."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text))


def section(eyebrow: str, title: str, desc: str = "") -> None:
    """A page heading in the Solar style: small green label, big tight title, grey intro."""
    st.html(f'<div class="nli-section"><span class="nli-eyebrow">{eyebrow}</span>'
            f"<h2>{title}</h2>{f'<p>{md_to_html(desc)}</p>' if desc else ''}</div>")


def card_title(title: str, sub: str = "") -> None:
    st.html(f'<div class="nli-card-title">{title}</div>'
            + (f'<div class="nli-card-sub">{md_to_html(sub)}</div>' if sub else ""))


def note(text: str) -> None:
    st.html(f'<div class="nli-note"><div>{text}</div></div>')


def go_to(page: str) -> None:
    """Button callback: switch the navigation to another page."""
    st.session_state["page"] = page


def top_bar() -> None:
    st.html(
        '<div class="nli-bar"><div class="nli-logo"><span class="nli-mark"></span>Nasi Lemak Index</div>'
        f'<div class="nli-updated">Latest complete week: {data.latest_complete_week():%d %b %Y}'
        f' &nbsp;·&nbsp; <a href="{REPO}" target="_blank">GitHub</a></div></div>'
    )


def footer() -> None:
    st.html(f"""
    <div class="nli-footer">
      <div><h4>Nasi Lemak Index</h4>
        <p>Malaysia's grocery prices, decoded, from the government's own PriceCatcher survey.
        Figures are medians backed by at least 3 shops; price outliers are excluded. Refreshed several times a day.</p></div>
      <div><h4>Data</h4>
        <p><a href="https://open.dosm.gov.my/data-catalogue/pricecatcher" target="_blank">PriceCatcher on OpenDOSM</a></p>
        <p><a href="https://creativecommons.org/licenses/by/4.0/" target="_blank">Licence: CC BY 4.0</a></p>
        <p>State boundaries: DOSM open data</p></div>
      <div><h4>Project</h4>
        <p><a href="{REPO}" target="_blank">Source code (MIT)</a></p>
        <p><a href="{REPO}/blob/main/docs/insights.md" target="_blank">Method and insights</a></p></div>
      <div class="legal">Data: PriceCatcher, Ministry of Domestic Trade and Cost of Living (KPDN) and the
        Department of Statistics Malaysia (DOSM), via OpenDOSM and data.gov.my, licensed CC BY 4.0.
        Not an inflation index: that's DOSM's Consumer Price Index.</div>
    </div>""")


# =============================================================================================
# Page 1: Overview
# =============================================================================================

def headline_findings() -> list[tuple[str, str]]:
    """The headline findings as (big number, sentence), recomputed from the insight tables
    (so they're never stale)."""
    out = []

    d = data.csv("insight_basket_district_quarter")
    nl = d[d["basket"] == "Nasi Lemak"].sort_values("basket_cost")
    if len(nl) > 1:
        lo, hi = nl.iloc[0], nl.iloc[-1]
        out.append((
            f"+{100 * (hi.basket_cost / lo.basket_cost - 1):.0f}%",
            f"**Where you live matters.** The same Nasi Lemak basket costs {rm(lo.basket_cost)} in "
            f"{lo.district} ({lo.state}) and {rm(hi.basket_cost)} in {hi.district} ({hi.state})."
        ))

    f = data.csv("insight_festive_rise")
    festive = f[(f["placebo_rise_pct"] < 0) & (f["years_up_5pct"] >= 0.75 * f["years"])]
    tops = []
    for festival in ["Hari Raya Aidilfitri", "Chinese New Year"]:
        top = festive[festive["festival"] == festival].nlargest(1, "avg_rise_pct")
        if not top.empty:
            tops.append((festival, top.iloc[0]))
    if tops:
        biggest = max(tops, key=lambda t: t[1].avg_rise_pct)[1]
        parts = [f"{pretty(t['item'])} +{t.avg_rise_pct:.0f}% before {FESTIVAL_SHORT[fest]}" for fest, t in tops]
        out.append((f"+{biggest.avg_rise_pct:.0f}%",
                    "**Festive spikes are real but narrow:** " + "; ".join(parts)
                    + ". Most items don't move at all."))

    s = data.csv("insight_storetype_premium")
    wet = s[(s["item_group"] == "All items") & (s["premise_type"] == "Pasar Basah")]
    if not wet.empty:
        out.append((
            f"{wet.iloc[0].median_premium_pct:+.0f}%",
            "**Wet markets aren't the cheap option.** Same item, same district, same month, "
            "compared with supermarkets."
        ))

    e = data.csv("insight_east_west_item").merge(data.items()[["item_code", "item_category"]], on="item_code")
    sea = e[e["item_category"] == "BAHAN LAUT"]["east_gap_pct"].median()
    out.append((
        f"{(e['east_gap_pct'] > 0).mean():.0%}",
        f"**East Malaysia pays more** for that share of {len(e)} items, **but less for seafood** "
        f"(median {sea:+.0f}%)."
    ))

    acc = data.csv("forecast_accuracy")
    best = acc[(acc["horizon"] == "1-8") & acc["is_best"]]
    simple = best["model"].isin(["naive", "seasonal_naive"]).sum()
    out.append((
        f"{simple} of {len(best)}",
        "**Prices are sticky.** Forecast items where a simple rule beat or matched the statistical models."
    ))
    return out


def page_overview() -> None:
    cov = data.csv("coverage_monthly")
    full_months = cov[cov["days_with_data"] >= 20]
    latest = full_months.iloc[-1]
    last_date = pd.to_datetime(cov["last_date"].max())

    with st.container(key="hero"):
        st.html(f"""
        <div class="nli-hero">
          <span class="nli-pill"><b>Updated daily</b>Prices up to {last_date:%d %b %Y}</span>
          <h1>Malaysia's grocery prices, decoded</h1>
          <p>Build a basket and see where it's cheapest, which items spike before Raya and CNY,
          and which shops charge more, from {cov['rows'].sum() / 1e6:,.0f} million government price checks.</p>
        </div>""")
        with st.container(horizontal=True, key="hero_ctas"):
            # Clicking runs go_to() first, which switches the navigation, then the page reruns.
            st.button("Build your basket", type="primary", key="cta_basket",
                      on_click=go_to, args=("Basket Builder",))
            st.button("See festive spikes", key="cta_festive", on_click=go_to, args=("Festive Spikes",))

    with st.container(key="kpis"):
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Prices analysed", f"{cov['rows'].sum() / 1e6:,.1f} M", help="Every daily shop price since Jan 2022")
        c2.metric("Shops surveyed", f"{latest['premises']:,}", help=f"In {latest.month}")
        c3.metric("Items tracked", f"{latest['items']:,}", help=f"In {latest.month}")
        c4.metric("Data up to", f"{last_date:%d %b %Y}".lstrip("0"))

    note(CAVEAT)

    section("Findings", "What the data says",
            "Recomputed from the latest tables every time the page loads. Method notes are on each tab.")
    cards = "".join(f'<div class="nli-finding"><div class="n">{html.escape(stat)}</div>'
                    f"<p>{md_to_html(text)}</p></div>" for stat, text in headline_findings())
    st.html(f'<div class="nli-findings">{cards}</div>')

    section("Trend", "What three baskets cost each week",
            "Malaysia-wide, since January 2022. Dotted lines are festivals.")
    with st.container(key="card_trend"):
        nat = data.csv("basket_cost_national_week")
        nat["week_start"] = pd.to_datetime(nat["week_start"])
        nat = nat[nat["week_start"] <= pd.Timestamp(data.latest_complete_week())]
        # On a phone the three full names don't fit in one row, so they're shortened there.
        phone_names = {"Nasi Lemak": "Nasi Lemak", "Student weekly": "Student", "Family weekly": "Family"}
        basket = st.segmented_control("Basket", list(BASKET_COLOURS), default="Nasi Lemak", required=True,
                                      key="ov_basket", label_visibility="collapsed",
                                      format_func=phone_names.get if IS_PHONE else None,
                                      width="stretch" if IS_PHONE else "content")
        series = nat[nat["basket"] == basket]
        fig = px.line(series, x="week_start", y="basket_cost",
                      labels={"week_start": "", "basket_cost": "Basket cost (RM)"},
                      color_discrete_sequence=[BASKET_COLOURS[basket]])
        fig.update_traces(line_width=2.5,
                          hovertemplate="Week of %{x|%d %b %Y}<br>RM %{y:.2f}<extra></extra>")
        cal = data.csv("festive_calendar", folder="reference")
        cal["date"] = pd.to_datetime(cal["date"])
        for row in cal[cal["date"].between(series["week_start"].min(), series["week_start"].max())].itertuples():
            fig.add_vline(x=row.date, line_width=1, line_dash="dot", line_color=GREY)
            if IS_PHONE:
                continue  # 15 festival names don't fit across a phone; the dotted lines stay
            fig.add_annotation(x=row.date, y=1, yref="paper", text=FESTIVAL_SHORT[row.festival],
                               showarrow=False, textangle=-90, font=dict(size=10, color="#6F7A72"),
                               xanchor="right")
        fig.update_layout(height=300 if IS_PHONE else 380, **CHART)
        st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG, theme=None)
        first, last = series.iloc[0], series.iloc[-1]
        st.caption(
            f"{basket}: {rm(first.basket_cost)} in the week of {first.week_start:%d %b %Y}, "
            f"{rm(last.basket_cost)} in the week of {last.week_start:%d %b %Y}. "
            "Quantities are illustrative; see the Basket Builder for what's in each basket."
        )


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
        # on a phone the note column pushes the quantity off screen, so it's left out
        column_order=("Item", "Quantity") if IS_PHONE else None,
        column_config={
            "Item": st.column_config.SelectboxColumn(
                "Item (unit as priced)", options=labels, required=True, width=190 if IS_PHONE else "large",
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
        colorscale=[[0, "#E6E1D4"], [1, "#E6E1D4"]], showscale=False, marker_line_color="#FFFDF8",
        hovertemplate="%{location}<br>Not every item is priced here<extra></extra>"))
    fig.add_trace(go.Choropleth(
        geojson=geo, featureidkey="properties.state", locations=ranking["state"], z=ranking["basket_cost"],
        colorscale=MAP_SCALE, marker_line_color="white",
        colorbar=(dict(title="RM", thickness=10, orientation="h", y=-0.02, yanchor="top", len=0.9)
                  if IS_PHONE else dict(title="RM", thickness=12)),
        customdata=ranking[["rank", "pct_above_cheapest"]],
        hovertemplate="<b>%{location}</b><br>RM %{z:.2f}<br>Rank %{customdata[0]}, "
                      "+%{customdata[1]:.1f}% vs cheapest<extra></extra>"))
    # Fixed frame showing both Peninsular and East Malaysia (Borneo).
    fig.update_geos(visible=False, lonaxis_range=[99.6, 119.4], lataxis_range=[0.8, 7.4],
                    projection_type="mercator")
    fig.update_layout(height=260 if IS_PHONE else 330, **{**CHART, "margin": dict(l=0, r=0, t=0, b=0)})
    return fig


def ranking_bar(ranking: pd.DataFrame, label_col: str, n: int) -> go.Figure:
    """Cheapest n (green) and dearest n (red) places as one horizontal bar chart.
    When every place fits, bars are shaded on the same scale as the map instead."""
    if len(ranking) <= 2 * n:
        show = ranking.iloc[::-1]  # cheapest at the top
        marker = dict(color=show["basket_cost"], colorscale=MAP_SCALE, line=dict(color="#E3DCCD", width=0.5))
    else:
        show = pd.concat([ranking.head(n), ranking.tail(n)]).iloc[::-1]
        marker = dict(color=[CHEAP if r <= n else DEAR for r in show["rank"]])
    labels = short_labels(show[label_col], 22) if IS_PHONE else show[label_col]
    fig = go.Figure(go.Bar(
        x=show["basket_cost"], y=labels, orientation="h", marker=marker,
        text=[rm(v) for v in show["basket_cost"]], textposition="outside", cliponaxis=False,
        customdata=show[["rank", "pct_above_cheapest"]],
        hovertext=show[label_col],
        hovertemplate="%{hovertext}<br>RM %{x:.2f} (rank %{customdata[0]}, +%{customdata[1]:.1f}%)<extra></extra>"))
    low = show["basket_cost"].min()
    # extra room on the right so the RM labels fit, more of it on a narrow phone
    fig.update_xaxes(range=[low * 0.9, show["basket_cost"].max() * (1.16 if IS_PHONE else 1.08)],
                     title="Basket cost (RM)")
    fig.update_layout(height=max(260 if IS_PHONE else 300, (24 if IS_PHONE else 26) * len(show)), **CHART)
    return fig


def page_basket_builder() -> None:
    section("Basket Builder", "Where in Malaysia is your basket cheapest?",
            "Each item's price in a place is the median of its weekly median prices over the period "
            "(it needs enough weeks with a price). A place only gets a basket cost when **every** item "
            "is priced there. Preset quantities are illustrative.")
    with st.container(key="card_basket"):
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
        with st.container(key="kpis_basket"):
            m1, m2, m3, m4 = st.columns(4)
        m1.metric("Cheapest district", rm(lo.basket_cost), lo.place, delta_color="off", delta_arrow="off")
        m2.metric("Dearest district", rm(hi.basket_cost), hi.place, delta_color="off", delta_arrow="off")
        m3.metric("Gap", rm(hi.basket_cost - lo.basket_cost), f"{hi.pct_above_cheapest:.1f}% more",
                  delta_color="inverse")
        m4.metric("Districts with every item", f"{len(d_rank)} of {total_districts}")

    map_col, state_col = st.columns([3, 2], gap="medium")
    if not states.empty:
        s_rank = data.basket_ranking(states, "state")
        with map_col, st.container(key="card_map", height="stretch"):
            card_title("By state", "Grey = not every item is sold there")
            st.plotly_chart(state_map(s_rank), width="stretch", config=PLOTLY_CONFIG, theme=None)
        with state_col, st.container(key="card_states", height="stretch"):
            card_title("State ranking", f"{len(s_rank)} of 16 states price every item")
            st.plotly_chart(ranking_bar(s_rank, "state", n=8), width="stretch", config=PLOTLY_CONFIG, theme=None)
    else:
        map_col.info("No state prices every item; see the district ranking below.")

    if districts.empty:
        st.info("No district prices every item over this period.")
        return

    with st.container(key="card_districts"):
        card_title("District ranking", "The 10 cheapest (green) and 10 dearest (red). Kuala Lumpur "
                   "appears by area (e.g. Segambut, Cheras), as in the government data.")
        st.plotly_chart(ranking_bar(d_rank, "place", n=6 if IS_PHONE else 10), width="stretch", config=PLOTLY_CONFIG, theme=None)

    compare = st.container(key="card_compare")
    with compare:
        card_title("Compare two districts item by item")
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
    compare.dataframe(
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
    section("Festive Spikes", "Which items spike before Raya, CNY and Deepavali?",
        "Rise = average national median price in the 3 weeks up to the festival vs the item's own "
        "median 9 to 12 weeks before. **Placebo** = the same calculation in a quiet window at least 14 weeks "
        "later with no festival in it: an item that rises just as much then is seasonal, not festive. "
        "Items seen in 3+ festival years with 100+ shops every week.")
    rise = data.csv("insight_festive_rise")
    c1, c2, c3 = st.columns([2, 2, 1])
    festival = c1.radio("Festival", list(FESTIVAL_SHORT), horizontal=True, key="fs_festival")
    only_festive = c2.toggle("Hide items that also rise later (seasonal)" if IS_PHONE else
                             "Hide items that also rise in the placebo window", value=True, key="fs_only")
    top_n = c3.number_input("Show top", 5, 30, 8 if IS_PHONE else 12, key="fs_n")

    f = rise[rise["festival"] == festival].copy()
    if only_festive:
        f = f[f["placebo_rise_pct"] < f["avg_rise_pct"] / 2]
    f = f.nlargest(int(top_n), "avg_rise_pct").iloc[::-1]
    f["full"] = f["item"].map(pretty) + " (" + f["unit"] + ")"
    f["label"] = short_labels(f["full"])

    years_total = rise[rise["festival"] == festival]["years"].max()
    card = st.container(key="card_festive")
    card.markdown(f"**Typical item before {festival}: "
                f"{rise[rise['festival'] == festival]['avg_rise_pct'].median():+.1f}%.** "
                f"Only {(rise[(rise['festival'] == festival)]['avg_rise_pct'] >= 5).sum()} of "
                f"{(rise['festival'] == festival).sum()} items rise 5% or more on average.")

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=f["avg_rise_pct"], y=f["label"], orientation="h", name="Rise before festival" if IS_PHONE else "Rise before the festival",
        marker=dict(color=SAMBAL, cornerradius=4),
        text=[f"{v:+.0f}%" for v in f["avg_rise_pct"]], textposition="outside", cliponaxis=False,
        textfont=dict(size=12, color=INK),
        customdata=f[["full", "years_up_5pct", "years", "median_peak_week"]],
        hovertemplate="<b>%{customdata[0]}</b><br>Avg rise %{x:+.1f}%<br>Up 5%+ in %{customdata[1]} of "
                      "%{customdata[2]} years<br>Top price first reached in week %{customdata[3]} "
                      "(0 = festival week)<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=f["placebo_rise_pct"], y=f["label"], mode="markers",
        name="Placebo (quiet weeks)" if IS_PHONE else "Same check in a quiet window (placebo)",
        marker=dict(symbol="circle-open", size=9, color=INK, line=dict(width=2)),
        customdata=f[["full"]],
        hovertemplate="<b>%{customdata[0]}</b><br>Placebo %{x:+.1f}%<extra></extra>"))
    fig.add_vline(x=0, line_color="#A3ABA4", line_width=1)
    fig.update_layout(height=max(300 if IS_PHONE else 340, 34 * len(f)), xaxis_title="Average price change (%)",
                      bargap=0.35,
                      legend=dict(orientation="h", x=0, y=1.0, yanchor="bottom", title=""),
                      **{**CHART, "margin": dict(l=10, r=40, t=50, b=10)})
    card.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG, theme=None)
    note = f"Up to {years_total} festivals since 2022 is a small sample; CNY also falls in the monsoon."
    if festival == "Hari Raya Aidilfitri":
        note += (f" Raya uses {years_total} years: in 2024 and 2025 its baseline weeks fell in the CNY "
                 "run-up, so those years are left out.")
    card.caption(note)

    card2 = st.container(key="card_festive_item")
    with card2:
        card_title("Look at one item, year by year", "Price index: weeks -12 to -9 before the festival = 100")
    window = data.csv("festive_window")
    window = window[window["festival"] == festival]
    choices = f.iloc[::-1]["item_code"].tolist() + sorted(set(window["item_code"]) - set(f["item_code"]))
    item = card2.selectbox("Item", choices, format_func=data.item_label, key="fs_item")
    w = window[window["item_code"] == item].sort_values(["year", "week_offset"])
    fig2 = px.line(w, x="week_offset", y="price_index", color=w["year"].astype(str), markers=True,
                   labels={"week_offset": "Weeks from festival (0 = festival week)",
                           "price_index": "Price index" if IS_PHONE else "Price index (weeks -12 to -9 = 100)", "color": "Year"},
                   custom_data=["median_price", "n_shops"],
                   color_discrete_sequence=[GREY, TIMUN, KACANG, EGG, LEAF, SAMBAL])
    fig2.update_traces(hovertemplate="Week %{x}: index %{y:.1f}<br>RM %{customdata[0]:.2f}, "
                                     "%{customdata[1]} shops<extra></extra>")
    fig2.add_hline(y=100, line_dash="dot", line_color=GREY)
    fig2.add_vline(x=0, line_color="#A3ABA4", line_width=1)
    fig2.update_layout(height=320 if IS_PHONE else 380, legend=dict(orientation="h", y=1.02, yanchor="bottom")
                       if IS_PHONE else {}, **CHART)
    card2.plotly_chart(fig2, width="stretch", config=PLOTLY_CONFIG, theme=None)


# =============================================================================================
# Page 4: Store-Type Premium
# =============================================================================================

def page_store_types() -> None:
    section("Store Types", "Which shops charge more for the same item?",
        "Like-for-like: each store type is compared with supermarkets for the **same item, in the "
        "same district, in the same month**. Typical premium = the middle of all those comparisons. "
        "Same item code doesn't guarantee the same freshness or pack quality.")
    p = data.csv("insight_storetype_premium")
    p["store_type"] = p["premise_type"].map(data.STORE_TYPES)
    p["group"] = p["item_group"].map(data.ITEM_GROUPS).fillna(p["item_group"])

    allp = p[p["item_group"] == "All items"].set_index("store_type")
    cols = st.container(key="kpis_store").columns(len(allp))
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
    fig.add_vline(x=0, line_color=INK, line_width=1, annotation_text="Supermarket price",
                  annotation_position="bottom right")
    if IS_PHONE:  # five long store names: legend in its own space above the dots
        fig.update_layout(height=500, xaxis_title="Price vs supermarket (%)",
                          legend=dict(orientation="h", x=0, y=1.02, yanchor="bottom", title=""),
                          **{**CHART, "margin": dict(l=4, r=8, t=110, b=8)})
    else:
        fig.update_layout(height=440, legend=dict(orientation="h", y=1.12, title=""), **CHART)
    months = pd.to_datetime(pd.concat([p["first_month"], p["last_month"]]))
    with st.container(key="card_premium"):
        card_title("Typical price vs supermarkets, by item group",
                   f"Months {months.min():%b %Y} to {months.max():%b %Y}. Bigger dots = more comparisons.")
        st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG, theme=None)

    card = st.container(key="card_store_item")
    card.html('<div class="nli-card-title">Check it yourself: one item in one district, by store type</div>')
    dims = data.csv("dim_district")
    c1, c2, c3 = card.columns([1, 1, 2])
    state = c1.selectbox("State", sorted(dims["state"].unique()),
                         index=sorted(dims["state"].unique()).index("Selangor"), key="st_state")
    in_state = dims[dims["state"] == state].sort_values("district")
    busiest = int(in_state["shops"].values.argmax())  # start on the district with the most shops
    district = c2.selectbox("District", in_state["district"].tolist(), index=busiest, key="st_district")
    options = data.storetype_items(state, district)
    if options.empty:
        card.info("This district doesn't have the same item priced in two store types.")
        return
    item = c3.selectbox("Item", options["item_code"].tolist(), format_func=data.item_label, key="st_item")
    prices = data.storetype_prices(item, state, district)
    fig2 = px.line(prices, x="month", y="median_price", color="store_type", markers=True,
                   color_discrete_map=STORE_COLOURS, custom_data=["n_shops"],
                   labels={"month": "", "median_price": "Median price (RM)", "store_type": "Store type"})
    fig2.update_traces(hovertemplate="%{x|%b %Y}: RM %{y:.2f} (%{customdata[0]} shops)<extra></extra>")
    fig2.update_layout(height=360, **CHART)
    card.plotly_chart(fig2, width="stretch", config=PLOTLY_CONFIG, theme=None)


# =============================================================================================
# Page 5: East vs West
# =============================================================================================

def page_east_west() -> None:
    section("East vs West", "Is East Malaysia more expensive?",
        "Same items in both regions over the last 13 complete weeks. Each region's price is the median "
        "of its state medians (East = Sabah, Sarawak, Labuan). Items sold in 2+ East and 8+ Peninsular states.")
    e = data.csv("insight_east_west_item").merge(data.items()[["item_code", "group", "item_category"]], on="item_code")
    m1, m2, m3, m4 = st.container(key="kpis_east").columns(4)
    m1.metric("Items compared", len(e))
    m2.metric("Dearer in the East", f"{(e['east_gap_pct'] > 0).mean():.0%}")
    m3.metric("Typical gap", f"{e['east_gap_pct'].median():+.1f}%")
    m4.metric("Seafood", f"{e[e['item_category'] == 'BAHAN LAUT']['east_gap_pct'].median():+.0f}%",
              help="Median gap for fish and seafood items")

    card = st.container(key="card_east")
    c1, c2 = card.columns([3, 1])
    groups = c1.multiselect("Item groups", sorted(e["group"].unique()), default=sorted(e["group"].unique()),
                            key="ew_groups")
    n = c2.slider("Items each side", 5, 25, 8 if IS_PHONE else 12, key="ew_n")
    sub = e[e["group"].isin(groups)]
    show = pd.concat([sub.nsmallest(n, "east_gap_pct"), sub.nlargest(n, "east_gap_pct")]).drop_duplicates("item_code")
    show = show.sort_values("east_gap_pct")
    show["full"] = show["item"].map(pretty) + " (" + show["unit"] + ")"
    show["label"] = short_labels(show["full"])
    fig = go.Figure(go.Bar(
        x=show["east_gap_pct"], y=show["label"], orientation="h", marker_cornerradius=4,
        marker_color=[CHEAP if v < 0 else DEAR for v in show["east_gap_pct"]],
        customdata=show[["east_price", "peninsular_price", "group", "full"]],
        hovertemplate="<b>%{customdata[3]}</b><br>East RM %{customdata[0]:.2f} vs Peninsular RM "
                      "%{customdata[1]:.2f}<br>%{x:+.1f}% (%{customdata[2]})<extra></extra>"))
    fig.add_vline(x=0, line_color="#A3ABA4", line_width=1)
    fig.update_layout(height=max(360, 24 * len(show)), xaxis_title="East Malaysia vs Peninsular (%)", **CHART)
    card.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG, theme=None)
    card.caption("Green = cheaper in East Malaysia, red = dearer. Price-controlled goods (sugar, cooking oil) cost the same.")


# =============================================================================================
# Page 6: Forecast
# =============================================================================================

MODEL_NAMES = {"naive": "Same as this week (naive)", "seasonal_naive": "Same week last year (seasonal naive)",
               "ets": "ETS (exponential smoothing)", "holt_winters": "Holt-Winters (with yearly season)"}
# shorter names for the narrow tables and legends on a phone
MODEL_SHORT = {"naive": "Same as this week", "seasonal_naive": "Same week last year",
               "ets": "ETS", "holt_winters": "Holt-Winters"}


def page_forecast() -> None:
    section("Forecast", "What happens next? 8-week price forecasts",
        "National weekly median price. Each method was backtested by pretending it was each of the last "
        "52 weeks, forecasting 8 weeks ahead and comparing with what happened. Error = MAPE (average % off). "
        "The shaded band is an 80% range taken from each method's own past errors.")
    fc = data.csv("forecast_item_week")
    fc["week_start"] = pd.to_datetime(fc["week_start"])
    acc = data.csv("forecast_accuracy")

    card = st.container(key="card_forecast")
    c1, c2 = card.columns([1, 1])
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
                             fill="toself", fillcolor="rgba(61,122,87,0.14)", mode="lines", line=dict(width=0),
                             name="80% range", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=actual["week_start"], y=actual["price"], name="Actual", line=dict(color=INK, width=2),
                             hovertemplate="%{x|%d %b %Y}: RM %{y:.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=pred["week_start"], y=pred["price"], name="Forecast",
                             line=dict(color=LEAF, dash="dash", width=2.5),
                             customdata=pred[["low_80", "high_80"]],
                             hovertemplate="%{x|%d %b %Y}: RM %{y:.2f}<br>80%: RM %{customdata[0]:.2f}"
                                           " to %{customdata[1]:.2f}<extra></extra>"))
    fig.update_layout(height=400, yaxis_title="RM", legend=dict(orientation="h", y=1.1), **CHART)
    card.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG, theme=None)

    a = acc[acc["item"] == item]
    overall = a[a["horizon"] == "1-8"].copy()
    overall["Method"] = overall["model"].map(MODEL_SHORT if IS_PHONE else MODEL_NAMES)
    by_h = a[a["horizon"] != "1-8"].copy()
    by_h["horizon"] = by_h["horizon"].astype(int)
    by_h["Method"] = by_h["model"].map(MODEL_SHORT if IS_PHONE else MODEL_NAMES)

    t_col, h_col = st.columns([2, 3], gap="medium")
    with t_col, st.container(key="card_mape", height="stretch"):
        card_title("Backtest error", "Average over 1 to 8 weeks ahead")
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
    with h_col, st.container(key="card_horizon", height="stretch"):
        card_title("Error by how far ahead")
        fig2 = px.line(by_h.sort_values("horizon"), x="horizon", y="mape", color="Method", markers=True,
                       labels={"horizon": "Weeks ahead", "mape": "Error (MAPE, %)"},
                       color_discrete_sequence=[GREY, LEAF, SAMBAL, EGG])
        fig2.update_layout(height=340 if IS_PHONE else 300,
                           legend=dict(orientation="h", y=-0.3 if not IS_PHONE else -0.35, title=""), **CHART)
        st.plotly_chart(fig2, width="stretch", config=PLOTLY_CONFIG, theme=None)


# =============================================================================================
# Layout
# =============================================================================================

top_bar()

# The navigation. on_change="rerun" makes the tabs lazy: only the open page runs, so the first load
# is fast. bind="query-params" puts the page in the URL (?page=Forecast), so a link can open any tab.
tabs = st.tabs(PAGES, key="page", on_change="rerun", bind="query-params")
pages = [page_overview, page_basket_builder, page_festive, page_store_types, page_east_west, page_forecast]
for tab, page in zip(tabs, pages):
    if not tab.open:
        continue
    with tab:
        if page is page_overview:
            page()  # its buttons switch pages, which needs a full rerun
        else:
            # A fragment re-runs only its own page when you click something in it, so it stays fast.
            st.fragment(page)()

footer()
