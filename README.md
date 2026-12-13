# 🍛 Nasi Lemak Index: Malaysia's grocery prices, decoded

[![Daily data update](https://github.com/Faryaan-Khan/nasi-lemak-index/actions/workflows/daily-update.yml/badge.svg)](https://github.com/Faryaan-Khan/nasi-lemak-index/actions/workflows/daily-update.yml)
[![Tests](https://github.com/Faryaan-Khan/nasi-lemak-index/actions/workflows/ci.yml/badge.svg)](https://github.com/Faryaan-Khan/nasi-lemak-index/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![DuckDB](https://img.shields.io/badge/SQL-DuckDB-FFF000?logo=duckdb&logoColor=black)
![Power BI](https://img.shields.io/badge/dashboard-Power%20BI-F2C811?logo=powerbi&logoColor=black)
[![Code licence: MIT](https://img.shields.io/badge/code-MIT-blue)](LICENSE)
[![Data: CC BY 4.0](https://img.shields.io/badge/data-CC%20BY%204.0-lightgrey)](https://creativecommons.org/licenses/by/4.0/)
![Last commit](https://img.shields.io/github/last-commit/Faryaan-Khan/nasi-lemak-index)
[![Open the live app](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://nasi-lemak-index.streamlit.app)
[![On GitHub's Eye View](https://img.shields.io/badge/on-GitHub's_Eye_View-39d0ff)](https://johnnythetank.github.io/githubs-eye-view/#layers=malaysia-grocery-basket)

**How much does a plate of nasi lemak cost to make in Kota Bharu compared with Kuala Lumpur? Do
chicken and chilli prices jump before Hari Raya? Does the hypermarket really charge more than the
wet market down the road?**

This project answers those questions with the Malaysian government's own price data: **130 million
price records** since January 2022 from nearly 4,000 shops in every state, collected by KPDN field officers and published
by DOSM. Build a shopping basket and see where in Malaysia it's cheapest, which items spike before
festive seasons, and which store types charge more for the same item.

**▶ Try it live: [nasi-lemak-index.streamlit.app](https://nasi-lemak-index.streamlit.app)**: build any
basket and see it priced across every state and district, updated every night.

> **Status (Nov 2026):** the data pipeline is live and refreshes itself every night, and the
> 130M rows since 2022 are profiled, cleaned (Phase 2), aggregated into dashboard-ready tables
> (Phase 3), and turned into basket costs and festive price windows using official holiday dates
> (Phase 4), analysed (Phase 5, below) and forecast 8 weeks ahead (Phase 6). The Power BI dashboard
> (Phase 7) is next. See the [roadmap](#roadmap).

---

## The questions

| # | Question | Business angle |
|---|---|---|
| 1 | **Where is my basket cheapest?** Basket cost by state and district, as a map and a ranking. | Regional pricing, cost-of-living gaps |
| 2 | **What spikes before Raya, CNY and Deepavali?** Which items rise, by how much, and how many weeks before. | Seasonal demand planning, promo timing |
| 3 | **Which store types charge a premium?** Hypermarket vs supermarket vs minimart vs wet market, same item, same district. | Channel pricing, competitive positioning |
| 4 | **What happens next?** A 4–8 week price forecast for key items (chicken, eggs, rice, onions, chilli). | Procurement and budgeting |

## Key findings

Snapshot from the nightly tables (last quarter to 22 Nov 2026; festivals 2022 to 2026). Full
write-up with methods and caveats: [`docs/insights.md`](docs/insights.md).

1. **Where you shop matters more than which state you're in.** The same Nasi Lemak basket costs
   RM 20.81 in Kuala Muda (Kedah) and RM 25.55 in Segambut (KL), **23% more**. For a family basket
   the gap is RM 29 a week, about RM 1,500 a year.
2. **Festive spikes are real but narrow.** Most items don't move at all before festivals. The ones
   that do are festive cooking produce: **red grapes +42% and limes +32% before Raya** (3 years:
   2022, 2023 and 2026, since in 2024 and 2025 Raya's baseline weeks fell in the CNY run-up),
   **long brinjal +45% and shallots +30% before CNY**, **shallots +13% before Deepavali**. Each was checked
   against a placebo window in a quiet stretch of the year with no festival in it. Tomatoes jump
   about 56% before CNY, but they jump nearly as much (47%) in the quiet window, so that's mostly
   seasonal.
3. **Wet markets aren't the cheap option.** Like-for-like (same item, same district, same month),
   wet markets charge about **11% more** than supermarkets, and 34% more for dry goods like onions
   and garlic. Hypermarkets cost about the same as supermarkets.
4. **East Malaysia pays more for most things, but less for fish.** 63% of comparable items cost more
   in Sabah, Sarawak and Labuan (chillies about double), but **seafood is about 20% cheaper**.
   Price-controlled sugar and cooking oil cost exactly the same everywhere.
5. **Prices are sticky, so simple forecasts win.** Backtested over a year, "next week = this week"
   beat a statistical ETS model for chicken, rice and onions; eggs and chillies follow a yearly
   pattern, so "same week last year" wins for them.

## What the data looks like

These come from the pipeline's own coverage table,
[`data/marts/coverage_monthly.csv`](data/marts/coverage_monthly.csv), which updates daily.

- **130,548,639 price records** from January 2022 to November 2026, about 170 MB of compressed
  parquet, queried on a laptop with DuckDB.
- **1.4 to 2.7 million prices a month**, covering ~340 items at ~2,100 shops.
- **The survey changed shape in mid-2025:** shops covered jumped from ~1,670 to ~2,400 in July
  2025 (settling at ~2,100 since), and the item list shrank from ~515 to ~345 in August 2025. Any trend analysis has to compare
  like with like across that break.
- **Collection gaps are real:** some months are missing days (October 2026 starts on the 10th),
  so every weekly figure carries an observation count.
- Data quirks found and documented before cleaning: placeholder `-1` shop and item codes,
  inconsistent category labels, ~1.9% of rows with item codes missing from the item lookup, and
  items dropped from the survey (ikan bilis hasn't been priced since July 2025).
  Full list in [`docs/schema.md`](docs/schema.md).

## How it works

```mermaid
flowchart LR
    A["data.gov.my<br/>PriceCatcher parquet<br/>(monthly files + lookups)"] -->|"src/download.py<br/>only changed files (ETag)"| B[("data/raw<br/>~130M rows")]
    B -->|"sql/*.sql<br/>DuckDB"| C[("data/staging<br/>cleaned, outliers flagged")]
    C -->|"sql/*.sql<br/>DuckDB"| D[("data/marts<br/>small aggregated tables")]
    D --> E["Power BI<br/>dashboard"]
    D --> F["Streamlit<br/>public web app"]
    G["GitHub Actions<br/>4 times a day"] -. runs .-> A
    H["src/checks.py + pytest<br/>data-quality gate"] -. "blocks bad data" .-> D
```

**Design choices**

- **SQL first, on millions of rows.** All heavy lifting is plain SQL in [`sql/`](sql/), run by
  DuckDB directly on parquet files. No database server, no loading 130M rows into pandas.
- **Thin, trustworthy marts.** Power BI and Streamlit only read small pre-aggregated tables in
  `data/marts/`. Figures use **medians**, and each one carries the observation count behind it.
- **Outliers are flagged, not deleted.** Unit mix-ups and typos are marked per item, month and
  region (Peninsular Malaysia, Sabah with Labuan, Sarawak), so ordinary East Malaysia prices
  aren't mistaken for typos. The decision stays visible and reversible.
- **One price per shop.** Each shop's median for the week or month comes first, then the median
  across shops, so a shop priced every day doesn't outweigh one priced once.

## Daily auto-refresh

A [GitHub Actions workflow](.github/workflows/daily-update.yml) runs **four times a day** (9 pm,
3 am, 9 am and 3 pm Malaysia time) on GitHub's servers, because GitHub often starts scheduled jobs
late or skips one. Runs with nothing new are cheap: nothing is downloaded or committed. Each run:

1. Restores the last run's raw files from the Actions cache.
2. Downloads **only files whose fingerprint (ETag) changed**, usually just the current month.
   A full re-check of every month since 2022 takes a few seconds.
3. Checks the raw data (expected columns, no missing or zero prices, data less than 14 days old).
4. Cleans all 130M rows and rebuilds the summary tables with DuckDB SQL.
5. Re-runs the 8-week forecast when prices changed, then runs the test suite on the cleaned data and summary tables. **If anything fails, nothing is published.**
6. Commits the small CSV tables and replaces the large ones on the
   [`data-latest` release](https://github.com/Faryaan-Khan/nasi-lemak-index/releases/tag/data-latest).

## Summary tables

Every figure is a **median** backed by **at least 3 shops**, with the price and shop counts on each row.

| Table | One row per | Rows | Get it |
|---|---|---|---|
| `dim_item` | item: name, unit, category | ~790 | [CSV](data/marts/dim_item.csv) |
| `dim_district` | district: state, region, shops by type | 169 | [CSV](data/marts/dim_district.csv) |
| `item_national_week` | item × week, all Malaysia, since 2022 | ~100k | [CSV](data/marts/item_national_week.csv) |
| `item_state_week` | item × state × week, last 2 years | ~414k | [parquet](https://github.com/Faryaan-Khan/nasi-lemak-index/releases/download/data-latest/item_state_week.parquet) |
| `item_district_week` | item × district × week, last 2 years | ~2.2M | [parquet](https://github.com/Faryaan-Khan/nasi-lemak-index/releases/download/data-latest/item_district_week.parquet) |
| `item_premisetype_district_month` | item × store type × district × month, last 2 years | ~825k | [parquet](https://github.com/Faryaan-Khan/nasi-lemak-index/releases/download/data-latest/item_premisetype_district_month.parquet) |
| `basket_cost_national_week` | basket × week, since 2022 | ~700 | [CSV](data/marts/basket_cost_national_week.csv) |
| `basket_cost_state_week` | basket × state × week | ~3.3k | [CSV](data/marts/basket_cost_state_week.csv) |
| `basket_cost_district_week` | basket × district × week | ~10.6k | [parquet](https://github.com/Faryaan-Khan/nasi-lemak-index/releases/download/data-latest/basket_cost_district_week.parquet) |
| `festive_window` | festival × item × week (−12 to +2), price index vs own baseline | ~76k | [CSV](data/marts/festive_window.csv) |
| `insight_*` | the Phase 5 answers: basket rankings, festive rises with placebo, store-type premiums, East vs West | small | [folder](data/marts/) |
| `forecast_item_week` / `forecast_accuracy` | 8-week forecasts with 80% bands for 5 items; backtest MAPE per model | small | [folder](data/marts/) |

Baskets (Nasi Lemak, Student weekly, Family weekly) are defined in
[`data/reference/baskets.csv`](data/reference/baskets.csv) with real item codes; quantities are
illustrative. Festival dates for 2022–2027 are in
[`data/reference/festive_calendar.csv`](data/reference/festive_calendar.csv), each with its official source.

The large tables live on a release that is overwritten nightly, so the git history doesn't grow
by megabytes every day.

The badge at the top shows whether last night's run passed.

## Tech stack

| Layer | Tool | Why |
|---|---|---|
| Ingestion | Python, `requests` | Resumable downloads with ETag change detection |
| Storage | Parquet | Compressed, columnar: a month of ~1.5M prices is ~2 MB |
| Transformation | **DuckDB SQL** | Fast analytical SQL on parquet, runs inside Python |
| Analysis | pandas (small tables only), statsmodels | Aggregated outputs, ETS forecast vs seasonal-naive baseline |
| Quality | pytest, `src/checks.py` | Automated checks gate every refresh |
| Automation | GitHub Actions | Free nightly refresh, no server to run |
| Dashboard | **Power BI Desktop** | Data model, DAX measures, basket builder |
| Web app | Streamlit Community Cloud | Free public link to the core views |

## How to run it

Requires Python 3.11+. Commands are for Windows PowerShell.

```powershell
git clone https://github.com/Faryaan-Khan/nasi-lemak-index.git
cd nasi-lemak-index
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

.\.venv\Scripts\python.exe src\check_remote.py   # smoke test: DuckDB reads PriceCatcher over HTTPS
.\.venv\Scripts\python.exe src\download.py --all # everything since 2022 into data/raw (default: last 24 months)
.\.venv\Scripts\python.exe src\checks.py         # data-quality checks
.\.venv\Scripts\python.exe src\build.py          # run sql/ files: clean 130M rows and build tables (~7 min)
.\.venv\Scripts\python.exe -m pytest             # tests
.\.venv\Scripts\streamlit.exe run app\streamlit_app.py  # the web dashboard on http://localhost:8501
```

The web app only needs `data/marts/` (and downloads the three big tables from the nightly
release), so you can run it without downloading or building anything.

On macOS or Linux, use `.venv/bin/python` and forward slashes instead.

## Roadmap

| Phase | What | Status |
|---|---|---|
| 0 | Setup, folder structure, remote parquet smoke test | ✅ Done |
| 1 | Resumable downloader, data-quality checks, daily GitHub Actions refresh | ✅ Done |
| 2 | Profile the data and clean it in SQL (placeholders, outliers, name standardisation) | ✅ Done |
| 3 | Marts: weekly item × district/state/national medians, store-type × district monthly medians | ✅ Done |
| 4 | Basket definitions (Nasi Lemak, Student, Family) and an official festive calendar | ✅ Done |
| 5 | Analysis: cheapest regions, festive spikes, store-type premium, East vs West Malaysia | ✅ Done |
| 6 | Forecast for 3–5 key items, ETS vs seasonal-naive baseline, holdout MAPE reported honestly | ✅ Done |
| 7 | Power BI dashboard: Overview, Basket Builder, Festive Spikes, Store-Type Premium, Forecast | ⏳ Planned |
| 8 | Streamlit web version with a free public link ([live](https://nasi-lemak-index.streamlit.app), code in [`app/`](app/)) | ✅ Done |
| 9 | Polish: screenshots, headline insights, write-up | ⏳ Planned |

## Project layout

```
.github/             workflows (nightly refresh, tests), Dependabot, issue and PR templates
data/raw, staging/   downloaded and cleaned parquet (git-ignored, too big for git)
data/marts/          small aggregated tables for Power BI / Streamlit
data/reference/      festive calendar, basket definitions
sql/                 numbered DuckDB SQL files, run in order
src/                 download, checks, build, forecast
notebooks/           exploration and profiling
dashboard/           Power BI file and screenshots
app/                 Streamlit web dashboard (app/sql/ holds its DuckDB queries)
docs/                notes.md (how and why, per phase), schema.md (data quirks), insights.md
tests/               pytest tests
```

## Important caveat

PriceCatcher is built for **price surveillance of specific items in specific places**, not for
measuring inflation. The Consumer Price Index (CPI) is Malaysia's official inflation measure.
"Nasi Lemak Index" is a playful basket name, not an inflation index.

## Limitations

- Coverage changes over time (items and shops are added and dropped), so long-run trends are only
  reported for items present throughout.
- Some days and weeks are thin or missing; figures show the observation count behind them.
- Restaurants and food courts appear as shop types but have no prices since 2022, so
  the analysis covers grocery retail only (supermarkets, hypermarkets, minimarts, wet markets,
  sundry shops).
- About 0.7% of prices are flagged as outliers (typos, unit mix-ups) and left out of the figures
  (0.69% in Peninsular Malaysia, 0.66% in Sabah and Labuan, 0.58% in Sarawak); 1.9%
  have item codes the government lookup doesn't name, so they're excluded from item-level results.

More detail in [`docs/schema.md`](docs/schema.md) and [`docs/notes.md`](docs/notes.md).

## Security

The repo and app are hardened end to end: least-privilege, SHA-pinned GitHub Actions, pinned
library versions with Dependabot updates, secret scanning with push protection, a protected
`main` branch, and an app whose SQL is always parameterised and whose database is sandboxed.
Details, and how to report a problem privately, are in [SECURITY.md](SECURITY.md).
Contributions and data corrections are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Data source and licence

Data: **PriceCatcher**, Ministry of Domestic Trade and Cost of Living (KPDN) and the Department of
Statistics Malaysia (DOSM), via [OpenDOSM](https://open.dosm.gov.my/data-catalogue/pricecatcher)
and [data.gov.my](https://data.gov.my), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Code: [MIT licence](LICENSE).

## About

Built by **Faryaan Khan**, final-year Computer Science student. Every design choice is
explained in [`docs/notes.md`](docs/notes.md).
