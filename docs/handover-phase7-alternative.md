# Handover: Phase 7 alternative, a live web dashboard (Streamlit)

Written 6 Dec 2026 before building, from the repo as it stood (`main` at `c2335b1`). It is the brief
the Streamlit app in `app/` was built against. The Power BI dashboard (Phase 7 proper) is being
built separately and is not touched by this work.

## 1. Why this exists

Phase 7 in the project plan is a Power BI dashboard. Power BI Desktop is Windows-only, and "Publish to
web" needs a work/school licence the project doesn't have yet, so a recruiter can't click a link and
see it. This alternative gives the same views as a **free public web app** that anyone can open in a
browser, and that refreshes itself every night from the existing pipeline. It also covers most of
Phase 8 (Streamlit version) early.

## 2. Project goal (one paragraph)

"Nasi Lemak Index" turns the government's PriceCatcher data (130.5M daily shop prices since Jan
2022) into answers anyone in Malaysia gets immediately: where my grocery basket is cheapest, which
items spike before Raya / CNY / Deepavali, which store types charge more for the same item, and what
prices do next. It's aimed at data analyst / BI roles, so it must show SQL on millions
of rows, a simple honest forecast, clear written insights and a dashboard.

## 3. Data sources

| Source | What | Licence |
|---|---|---|
| PriceCatcher (KPDN + DOSM) via data.gov.my | Monthly price parquet files + item and premise lookups | CC BY 4.0, attribution required |
| DOSM `data-open` geodata (`administrative_1_state.geojson`) | State boundaries for the map, simplified to 3 decimals in `data/reference/malaysia_states.geojson` (260 KB) | DOSM open data licence, attribution |
| `data/reference/baskets.csv` | 3 preset baskets with real item codes and illustrative quantities | ours |
| `data/reference/festive_calendar.csv` | Official festival dates 2022–2027 with sources | ours |

Caveat that must appear in the app: PriceCatcher is for price surveillance of specific items in
specific places, **not** an inflation measure (that's CPI). "Nasi Lemak Index" is a basket name only.

## 4. Where the data lives (what the app reads)

The raw 130M rows never reach the app. The nightly GitHub Actions job (10 pm MYT) rebuilds small
tables in `data/marts/`:

| Table | Grain | Rows | Where | Used for |
|---|---|---|---|---|
| `dim_item.csv` | item | ~790 | git | names, units, groups |
| `dim_district.csv` | district | 169 | git | shop counts per district |
| `coverage_monthly.csv` | month | 59 | git | KPI cards (rows, shops, items) |
| `item_national_week.csv` | item × week, since 2022 | ~100k | git | item price history |
| `basket_cost_national_week.csv` | basket × week | ~710 | git | basket trend since 2022 |
| `item_state_week.parquet` | item × state × week, 2 yrs | ~414k | release `data-latest` | custom basket by state |
| `item_district_week.parquet` | item × district × week, 2 yrs | ~2.2M | release | custom basket by district |
| `item_premisetype_district_month.parquet` | item × store type × district × month | ~825k | release | store-type drill-down |
| `festive_window.csv` | festival × item × week −12..+2 | ~76k | git | festive line charts |
| `insight_*.csv` | Phase 5 answers | small | git | rankings, premiums, East vs West |
| `forecast_item_week.csv`, `forecast_accuracy.csv` | 5 items × 8 weeks, backtest MAPE | small | git | forecast page |

Large parquet files are on the GitHub release `data-latest`
(`https://github.com/Faryaan-Khan/nasi-lemak-index/releases/download/data-latest/<file>.parquet`),
overwritten nightly, so they don't bloat git. All figures are **medians** backed by **≥ 3 shops**,
outliers excluded, with counts on each row. Total the app needs: about 20 MB.

Key columns: `item_code`, `state`, `district`, `region` (Peninsular / East Malaysia),
`week_start` (Monday) or `month`, `median_price`, `n_obs`, `n_shops`, `premise_type` (Hypermarket,
Pasar Raya / Supermarket, Pasar Mini, Kedai Runcit, Pasar Basah).

## 5. What's done (Phases 0–6)

Downloader with ETag change detection, data checks, SQL cleaning with outlier flags, marts,
baskets, official festive calendar, Phase 5 insights (`docs/insights.md`), Phase 6 forecast
(naive / seasonal naive / ETS / Holt-Winters, 52-origin backtest). 50 pytest tests gate every
nightly refresh. Headline findings: district gaps up to ~23% for the same basket; festive spikes
only in a few fresh items (limes, grapes before Raya; brinjal, onions and shallots before CNY) with a placebo check;
wet markets ~11% dearer than supermarkets like-for-like; East Malaysia dearer for most items but
cheaper for seafood; naive forecasts beat ETS.

## 6. Dashboard requirements

| Page | Must show | Built from |
|---|---|---|
| Overview | KPI cards (prices analysed, shops, items, latest week), caveat, basket trend since 2022 with festival markers, headline findings computed from live data | coverage, basket_cost_national_week, insight_* |
| Basket Builder | Pick a preset basket or build your own (any item, any quantity); cost by state (map + ranking) and district (ranking), cheapest vs dearest gap in RM and %, item breakdown for one place | item_state_week, item_district_week (SQL at runtime) |
| Festive Spikes | Per festival: ranked items by average pre-festival rise with the placebo next to it; per item: price index by week, one line per year | insight_festive_rise, festive_window |
| Store-Type Premium | Typical premium vs supermarkets by store type and item group; drill-down for one item in one district | insight_storetype_premium, item_premisetype_district_month |
| East vs West | Diverging bar of the East-Malaysia price gap per item, by group | insight_east_west_item |
| Forecast | Last year of actuals, 8 weeks ahead with 80% band, backtest error per model, winner marked | forecast_* |
| Every page | Source + CC BY 4.0 footer, "not an inflation index" caveat | — |

Basket rules (same as `sql/04_insights.sql` §1, so the app and `docs/insights.md` agree): "last
quarter" = the 13 most recent complete weeks; an item's price in a place = median of its weekly
medians, needing ≥ 4 weeks; a basket is costed only where **every** item is priced. A test checks
the app's numbers equal `insight_basket_*_quarter.csv` for the preset baskets.

## 7. Chosen stack and why

| Choice | Why |
|---|---|
| **Streamlit** | Python only (no JavaScript), the stack already named in the project plan, free hosting, widely known |
| **DuckDB inside the app** | The custom basket is a real SQL query over 2.2M rows at click time, kept in readable `.sql` files in `app/sql/`; same engine as the pipeline |
| **Plotly** | Interactive charts (hover, zoom) and a map from a GeoJSON file, well documented |
| **State-level map, district ranking** | DOSM state boundaries match all 16 PriceCatcher states. District boundaries don't: 39 of 169 PriceCatcher "districts" aren't admin districts (KL is split by parliamentary seat, e.g. Segambut, Cheras). So districts get a ranked chart instead of a misleading map |
| `app/requirements.txt` | Streamlit Cloud uses the dependency file next to the entrypoint first, so the app installs only 5 libraries, not Jupyter/statsmodels |

## 8. Deploy plan

1. Code on a branch, tests pass locally, merge to `main` (the nightly job commits fresh CSVs to
   `main`, so the app must deploy from `main` to stay current).
2. On https://share.streamlit.io, sign in with GitHub, "Create app" → repo
   `Faryaan-Khan/nasi-lemak-index`, branch `main`, file `app/streamlit_app.py`, Advanced settings →
   Python 3.11. Pick a custom subdomain, e.g. `nasi-lemak-index.streamlit.app`.
3. Freshness: Streamlit Cloud redeploys when `main` changes (nightly CSV commits). The app
   re-downloads release parquet files when its copy is over 12 hours old.
4. Free-tier apps sleep after a period without visitors; the first visit wakes it (~30 s).

## 9. Open questions

- **District map:** a true district choropleth needs a boundary file matched to PriceCatcher's
  mixed admin-district / parliamentary-seat names (39 to map by hand). Worth it later?
- **Sabah and Sarawak in basket rankings:** preset baskets use a Peninsular rice brand, so East
  Malaysia drops out. Custom baskets can include them. A separate "East Malaysia basket" with local
  rice brands is a possible addition.
- **Basket quantities** are illustrative assumptions, not survey data; the app says so.
- **Power BI vs Streamlit** as the headline link in the README: decide once both exist.
- **Custom domain / screenshots / GIF** belong in Phase 9 polish.
