# Project notes (plain language, for interviews)

## Phase 0: Setup

**What I did**
- Created the folder layout (`data/`, `sql/`, `src/`, `docs/`, `dashboard/`, `app/`, `tests/`).
- Made a Python virtual environment (`.venv`) and a `requirements.txt` with DuckDB, pandas,
  pyarrow, requests, statsmodels, jupyter, matplotlib and pytest.
- Added a `.gitignore` so the big raw data, the venv and any secrets never get committed.
- Wrote `src/check_remote.py`, a smoke test where DuckDB reads PriceCatcher parquet files straight
  over HTTPS without downloading them first.
- Documented the schema and the first data quirks in `docs/schema.md`.

**Why these choices**
- **DuckDB** is a database that runs inside Python with no server to install. It can run SQL
  directly on parquet files, which is perfect for ~100M rows on a laptop. pandas would need the
  whole dataset in memory; DuckDB only reads the columns and rows a query needs.
- **Parquet** is a compressed, column-based file format. A month of ~1.4M prices is only ~2 MB.
- **A venv** keeps this project's library versions separate from anything else on my machine, so
  anyone can rebuild the same setup from `requirements.txt`.

**What I checked**
- The expected URL pattern is correct: lookups and monthly files from 2022-01 to 2026-11 all
  respond.
- DuckDB read 1,359,706 rows for October 2026 and summarised them in seconds.
- Early quirks: placeholder `-1` codes, a `Pasar Basah ` value with a trailing space, ~1.5% of rows
  with item codes not in the item lookup, and missing days (1â€“9 Oct 2026).

**Interview one-liner**
"I validated the government data source first, then used DuckDB so I could query millions of rows
with plain SQL on a laptop, and I wrote down every data quirk before cleaning anything."

## Phase 1: Download and daily auto-update

**What I did**
- `src/download.py` downloads both lookup tables and the monthly price files into `data/raw/`
  (last 24 months by default, `--all` for everything since January 2022).
- It prints, for each month, whether the file was new, updated or skipped, plus its size, row
  count and date range, and writes a one-row-per-month summary to `data/marts/coverage_monthly.csv`.
- `src/checks.py` checks the downloaded data: lookups not empty, the expected columns, no missing
  or zero prices, and the newest date is less than 14 days old.
- `tests/test_download.py` tests the month-list logic (e.g. crossing New Year).
- `.github/workflows/daily-update.yml` is a GitHub Action that runs on GitHub's servers (now four
  times a day, 9 pm, 3 am, 9 am and 3 pm Malaysia time; it started as once a night at 10 pm): download, tests, checks, then commit the updated summary tables.

**Why these choices**
- **Only fetch what changed.** Before downloading, the script asks the server for each file's
  ETag (a fingerprint that changes whenever the file changes) and compares it with the one saved
  last time in `data/raw/_manifest.json`. Finished months never change, so they are skipped. The
  current month grows every day, so it is re-downloaded. A full 24-month re-run with nothing new takes about 10 seconds.
- **Resumable.** Each file is written as `.part` first and only renamed when complete, and the
  manifest is saved after every file, so an interrupted run just picks up where it stopped.
- **Checks before commit.** If the government data ever arrives broken, the Action fails and
  nothing is committed, so the dashboards never show bad numbers.
- **GitHub Actions** is free for public repos and needs no server of my own. Raw files are kept
  in the Actions cache, not in git, because git is for code and small tables, not 100M rows.

**What I saw (24 Nov 2026 run)**
- 24 months (Dec 2024 to Nov 2026) = **47,365,287 rows**, about 60 MB of parquet on disk.
- Monthly volume fell from ~2.6M rows in early 2025 to ~1.4 to 1.9M in 2026.
- Many months have missing days (e.g. Feb 2026 has 25 of 28 days; Oct 2026 starts on the 10th),
  so later weekly figures need observation counts.
- All checks passed: 0 bad prices, 0 missing keys, latest date 2026-11-24.

**Interview one-liner**
"The pipeline refreshes itself daily on GitHub Actions, downloads only what changed using ETags,
and refuses to publish if data-quality checks fail."

## Phase 2: Explore and clean

**What I did**
- `notebooks/01_profile.ipynb` profiles the 47M raw rows with DuckDB: date coverage, shops per
  type and state, items per category, price extremes, and the result of the outlier rule.
- `sql/01_clean.sql` builds the clean table `data/staging/prices_clean.parquet` (47,365,287 rows,
  ~270 MB) plus tidy `dim_item` and `dim_premise` tables.
- `src/build.py` runs every file in `sql/` in order. The whole clean step takes ~10 seconds.
- `tests/test_clean.py` adds 7 tests on the cleaned data (no placeholders, no rows lost, names
  trimmed, East Malaysia defined correctly, outlier share small, 100x typos all flagged).

**What the profiling found**
- **Survey changed in mid-2025:** shops covered jumped from ~1,670 to ~2,390 in July 2025, and
  the item list shrank from ~515 to ~345 in August 2025. Trends must compare like with like.
- **No cooked food in recent data:** restaurants and food courts are in the shop list but have
  zero prices in the last 24 months. Active shop types: supermarkets (53% of prices), wet markets,
  hypermarkets, minimarts, sundry shops, and a few wholesalers.
- **Fresh produce dominates:** chicken, fish, vegetables and eggs are ~61% of all named prices.
- **Unknown items:** 41 item codes (1.9% of rows) are not in the item lookup, so we can't name them.
- **Typos:** the highest prices (RM 6,000 to 8,000 for baby formula that normally costs ~RM 80) are
  missing decimal points, i.e. 100x too high.
- **Trailing spaces:** 338 wet markets are labelled `Pasar Basah ` (with a space) and 22 `Pasar Basah`.
- Clean on other fronts: no duplicate prices for the same shop, item and day, no zero or missing prices.

**Cleaning decisions and why**
| Decision | Why |
|---|---|
| Drop placeholder shop/item `-1` | They have no name or location, so they can't be analysed |
| `trim()` all text | Stops one category splitting into two because of a hidden space |
| Keep unknown items, flag `item_known = false` | Deleting real data silently is worse than labelling it |
| **Flag** outliers, never delete | The decision stays visible and reversible; marts simply filter `NOT is_outlier` |
| Outlier = more than 3 x spread from the item's monthly median | Medians and IQR aren't pulled around by the typos themselves |
| Outlier limits per region (Peninsular, Sabah with Labuan, Sarawak), national when a region has under 30 prices that month | One national range flagged ordinary East Malaysia prices (local beef, produce) as typos, nearly all on the high side, which pulled East medians down and shrank the East vs West gap |
| Marts: each shop's median for the week (or month) first, then the median across shops | Shops are priced on 1 to 7 days a week; a median over every price let the shops priced most often count the most |
| Spread = larger of IQR and 10% of median | Price-controlled items (eggs) often have IQR = 0, which would flag a 10-sen difference |
| Repeated (date, shop, item) rows collapsed to one (median price) | Some 2022 files list the same shop's price for an item two or more times on one day, which counted that shop extra |
| Add `region` (East = Sabah, Sarawak, Labuan) | Needed for the "is East Malaysia more expensive?" question |
| Add `week_start` and `month` | Phase 3 marts group by these |

Result (all prices since 2022, built 13 Dec 2026): **about 0.7% of prices flagged**: 0.69% in
Peninsular Malaysia, 0.66% in Sabah and Labuan, 0.58% in Sarawak. With one national range the
shares were 0.55%, 1.84% and 1.85%, nearly all on the high side in the East. 100x typos are still
flagged. The baby and dry goods
groups have the most flags (~2% and ~1%), which fits pack-size and unit mix-ups.

**Which of the two changes did what** (measured on 13 Dec 2026 by building the regional limits on
their own, with the old median over every price, against the same raw data):

| Figure | Before both | Regional limits only | Both changes |
|---|---|---|---|
| Outlier share, Peninsular / Sabah and Labuan / Sarawak | 0.55% / 1.84% / 1.85% | 0.69% / 0.66% / 0.58% | same as regional only |
| Weekly national medians that change | | 4.7% | 23.8% |
| Median East gap | +3.6% | +3.5% | +3.4% |
| Items dearer in the East | 64% | 63% | 63% |
| Kedai runcit premium vs supermarkets | 5.2% | 5.1% | 5.6% |
| Nasi Lemak basket (week of 30 Nov) | RM 22.28 | RM 22.28 | RM 22.34 |
| Forecast error, chicken / red chilli / big onion | 4.61 / 10.03 / 4.96 | 4.60 / 10.03 / 4.93 | 4.31 / 9.12 / 5.67 |

- The **outlier shares** come only from the regional limits; the shop-first medians don't touch
  which prices are flagged.
- The **regional limits did what was expected for single items**: by keeping high East prices that
  the national range had thrown out, they raised the East gap for local dry bihun (22% to 44%),
  long red chillies (122% to 157%) and India shallots (21% to 28%). But they also flag more
  Peninsular prices (0.55% to 0.69%), mostly on the high side, so the **median** gap across all
  items moved only 0.1 point, down to +3.5%.
- The **shop-first medians** cause most of everything else: five times as many weekly medians move,
  the kedai runcit premium, the basket, the forecast errors and the festive figures. They took the
  other 0.1 point off the East gap, mainly through a few items where a handful of East shops priced
  several times a week had set the median: carrots (63% to 23%), turmeric (67% to 51%) and white
  radish (16% to 5%). The long red chilli rise from the regional limits is also pulled back.
- So the East vs West gap went **down**, not up, because the regional limits' effect on the median
  item is small and two-sided, and the shop-first medians lowered it further. The headline
  (East dearer for about 63% of items, gap about +3.5%) holds under both changes.

**Performance lesson**
The first version sorted all 47M rows before writing them and took 7 minutes. Removing the
unnecessary `ORDER BY` brought it to 10 seconds. Sorting is expensive; only do it when needed.

**Interview one-liner**
"I profiled 47 million rows before touching them, found that the survey's coverage changed in
mid-2025 and that some prices were 100 times too high, and flagged outliers with a robust
median-and-IQR rule instead of deleting them, so every cleaning decision is visible and reversible."

## Phase 3: Summary tables (marts)

**What I did**
- `sql/02_marts.sql` turns the 47M clean prices into six small tables in `data/marts/`:

| Table | One row per | Rows | Where it lives |
|---|---|---|---|
| `dim_item.csv` | item (name, unit, category) | 507 | git |
| `dim_district.csv` | district (region, shops of each type) | 169 | git |
| `item_national_week.csv` | item x week, all Malaysia (median, 25th/75th percentile) | ~34k | git |
| `item_state_week.parquet` | item x state x week | ~417k | GitHub release |
| `item_district_week.parquet` | item x district x week | ~2.2M | GitHub release |
| `item_premisetype_district_month.parquet` | item x store type x district x month | ~825k | GitHub release |

- `tests/test_marts.py` adds 18 tests (one row per key, at least 3 shops behind every figure,
  no missing or zero prices, every item and district has a name, percentiles in the right order).
- The daily GitHub Action now also cleans the data, rebuilds the marts and runs all 28 tests
  before publishing anything.

**Why these choices**
- **Medians, not means.** A few typo prices can drag an average a long way; a median barely moves.
- **At least 3 shops behind every figure**, with `n_obs` (prices) and `n_shops` (shops) on every
  row. One shop's price isn't a "district price". Counting shops, not prices, matters because
  one shop reports the same item every day.
- **Outliers and unnamed items are left out** of every mart (they stay flagged in staging).
- **Codes, not names, in the big tables.** Names live once in `dim_item`; Power BI joins them on
  `item_code`. This is a star schema: small dimension tables around fact tables.
- **`n_days` on the national table** shows partial weeks (e.g. the current week).
- **`is_thin` on the national table** marks weeks priced by under a quarter of the item's usual
  shops (`usual_shops`, the median over all its weeks). Thin weeks stay in the table but are left
  out of the festive analysis and the forecast, the same as a missing week.
- **Big tables go to a GitHub release, not git.** Git keeps every version of every file forever.
  Committing ~8 MB of changed tables daily would add gigabytes a year. A release called
  `data-latest` is overwritten each night and has a fixed download link Power BI can read.

**Sanity checks on the numbers (week of 16 Nov 2026)**
- Chicken (standard, 1 kg): RM 8.49 national median; cheapest state Johor RM 7.99, dearest Sabah
  RM 12.89.
- Grade A eggs (30): RM 14.99; Indian onions (1 kg): RM 4.20.
- First hint for Phase 5: for chicken in the same district and month, wet markets charge more
  than hypermarkets (median gap ~20%). To be tested properly across items in Phase 5.

**Still to come in Phase 4:** the basket-cost and festive-window tables need the basket
definitions and the official festival dates first, so they are built in Phase 4.

**Interview one-liner**
"I aggregated 47 million prices into a small star schema of medians, only reporting a figure when
at least three shops back it, and published the large tables as nightly release files so the
git history stays small."

**Fix after the first cloud run:** the 25th/75th percentiles came out one cent different on
GitHub's Linux server than on my Windows laptop (floating-point rounding when interpolating
between two prices), which would have caused a noisy commit every day. They now use
`quantile_disc`, which returns an actual observed price, so results are identical everywhere.
Week and month columns are now plain dates instead of timestamps.

## Phase 4: Baskets and festive calendar

**What I did**
- `data/reference/festive_calendar.csv`: Chinese New Year, Hari Raya Aidilfitri and Deepavali for
  2022 to 2027, every row with its source. 2023 to 2027 come from the Prime Minister's Department
  federal holiday schedules (kabinet.gov.my). Hari Raya dates depend on moon sighting, so past
  years were checked against the Keeper of the Rulers' Seal's declaration (e.g. 2026 was declared
  on 19 March for Saturday 21 March). 2022 isn't on the JPM page, so it comes from the official
  declaration (Raya) and state holiday lists (CNY, Deepavali). 2027 dates are marked `scheduled`.
- `data/reference/baskets.csv`: three baskets (Nasi Lemak, Student weekly, Family weekly) with
  real `item_code`s, the exact unit from the government item list, and a quantity.
- `sql/03_baskets_festive.sql` builds:
  - `basket_cost_national_week.csv`, `basket_cost_state_week.csv`, `basket_cost_district_week.parquet`
  - `festive_window.csv`: for every festival and item, weekly price index from 12 weeks before to
    2 weeks after, where the item's own baseline (median of weeks -12 to -9) = 100.
- `tests/test_reference.py`: 10 tests (every festival has a dated, sourced row per year; spot checks
  against official dates; basket items and units match the government list; basket costs only for
  complete baskets; festive index averages 100 in the baseline weeks).
- **The pipeline now uses the full history since January 2022: 130.5M rows.** One extra year of
  festivals isn't enough to compare patterns; five years is.

**Decisions and why**
| Decision | Why |
|---|---|
| Ikan bilis is **not** in the Nasi Lemak basket | It was dropped from the survey in July 2025 (last price 14 Jul 2025), so the basket would break mid-way. Said openly rather than swapped for something else |
| Rice = Beras Super Cap Rambutan 5% 10 kg | There's no unbranded rice item. This one is priced every week since Jan 2022, so baskets compare across all years (another popular brand only starts in Apr 2024) |
| Quantities are illustrative | They are my assumptions about a household's needs, not data. Item codes, units and prices are data |
| A basket cost is only shown when every item has a price there that week | A partial basket would look falsely cheap. Trade-off: the 18-item Family basket is complete in 47 districts, the Nasi Lemak basket in 77 |
| Festive baseline = weeks -12 to -9 | Far enough before the festival that festive buying hasn't started yet |
| Only festivals that have already happened | A future festival would show a half-empty window |
| CNY 2022 has no window | Its baseline weeks are in late 2021, before the data starts |

**First numbers (national, weekly medians)**
- Nasi Lemak basket: RM 19.42 average in 2022 vs RM 21.50 in 2026 so far. Student weekly
  RM 51.91 vs RM 56.12. Family weekly RM 135.57 vs RM 143.49.
- Latest Family weekly basket by state ranges from RM 141.67 (Kedah) upward; Sabah is missing
  because not every item has 3+ shops there each week.

**Performance lesson: 130 million rows on a laptop**
- The first full-history build filled 62 GB of temporary disk and crashed. DuckDB spills to disk
  when a query needs more memory than the laptop has (16 GB).
- Cause: one query asked for two `COUNT(DISTINCT ...)` at once over 130M rows. Each one alone takes
  about a minute; together they blew up. Fix: compute them in two steps and join.
- The detailed district / state / store-type tables now use the latest 104 weeks; only the national
  table keeps the full history (that's all the festive analysis needs).
- `src/build.py` now caps DuckDB's temporary disk use at 20 GB, so a heavy query fails cleanly
  instead of filling the disk. Full build: ~6 to 7 minutes.

**Data quirks found in the older data**
- 156 rows (2022 to 2023) use the placeholder shop `-1`, 1 row (2022) the placeholder item `-1`,
  and 273 rows (2024) point to shops missing from the shop list. All dropped (no location or name).

**Interview one-liner**
"I took the festival dates from the Prime Minister's Department schedules and checked the moon-sighting
ones against the official declarations, built baskets from real item codes and said openly when an
item, ikan bilis, had been dropped from the survey, and then scaled the pipeline to 130 million
rows by finding the one query that blew the memory."

**Fixes after the first full-history cloud run:** the data-quality gate stopped the run (nothing
was published). The 2022 files store `date` as a midnight timestamp instead of a plain date,
which broke the freshness check; the clean table now casts every date to `DATE`, with a test.
Basket costs now add up in exact `DECIMAL` arithmetic, because adding floating-point numbers in a
different order (DuckDB works in parallel) changed the last cent between runs.

## Phase 5: Analysis

**What I did**
- `sql/04_insights.sql` answers the four questions and writes five small result tables
  (`data/marts/insight_*.csv`). It runs every night with the rest of the pipeline, so the numbers
  can always be re-checked against fresh data.
- `docs/insights.md` writes up 7 headline findings in plain English, each with a chart idea.
- `tests/test_insights.py`: 6 tests (rankings start at RM 0 gap, net rise = rise - placebo, every
  festive row meets the evidence bar, store-type comparisons have 200+ pairs, East-West items are
  sold in enough states). 45 tests in total.

**Method choices and why**
| Choice | Why |
|---|---|
| "Last quarter" = 13 complete weeks, item medians first, then add up the basket | One week can be patchy; a quarter is steadier and lets a place count if each item is priced in 4+ weeks |
| Rank Peninsular states only for baskets | The basket's rice brand isn't sold in East Malaysia, so East Malaysia is compared item by item instead. Comparing different baskets would be unfair |
| Festive rise = average of weeks -2 to 0 vs median of weeks -12 to -9 | Using the single highest week would flatter noisy items: the maximum of 9 random weeks is above 100 even with no festival |
| **Placebo check**: same calculation in the first window 14+ weeks after each festival that has no festival in it | If an item rises just as much when nothing is celebrated, the "festive" rise is really seasonal or noise. A fixed "13 weeks later" was tried first, but it put Deepavali's placebo on CNY and CNY's on Raya, so it was replaced. The fixed check shows tomatoes before CNY are seasonal |
| **Peak week = the first week at the top price** (from 8 weeks before); `years_peak_tied` counts years where the top price lasted more than one week | Weekly medians are often round prices, so the top is shared by several weeks in most item-years. DuckDB's `arg_max` picks any of them, so the peak week could change from run to run; taking the earliest makes it stable and says when the price got there |
| Skip baseline weeks inside another festival's run-up | Raya's weeks -12 to -9 contained CNY in 2024 and 2025, which made Raya rises look smaller; those two Raya years drop out |
| Only items seen in 3+ festival years with 100+ shops every week | Small samples and thin coverage create fake spikes |
| Store-type premium vs supermarkets, same item + district + month | Like-for-like: otherwise a "premium" could just mean wet markets are in pricier districts |
| Typical premium = exp(median of log ratios) | Treats +10% and -10% symmetrically and isn't pulled by extreme pairs |
| East vs West: median of state medians, items sold in 2+ East and 8+ Peninsular states | Stops one state dominating and keeps the item list identical on both sides |

**Headline results** (details in `docs/insights.md`)
1. Same Nasi Lemak basket: RM 20.81 in Kuala Muda (Kedah) vs RM 25.55 in Segambut (KL), 23% more.
2. Kedah is the cheapest state; Putrajaya and KL the dearest. District gaps are about 2x state gaps.
3. Most items don't move before festivals (median change 0%); spikes are in a few fresh items.
4. Pre-Raya: red grapes +42%, limes +32% (3 of 3 usable years). Pre-CNY: long brinjal +45%, shallots +30%; tomatoes rise about 56% but nearly as much (47%) in the placebo window.
5. Wet markets are about 11% dearer than supermarkets like-for-like; hypermarkets cost about the same.
6. East Malaysia is dearer for 63% of items (chillies about 2x) but seafood is about 20% cheaper.
7. The Nasi Lemak basket costs about 11% more in 2026 than in 2022 (not an inflation measure).

**Honest limitations**
- CNY falls in the monsoon season; the placebo check reduces, but can't fully remove, weather effects.
- Only 4 to 5 festivals per type since 2022.
- Same item code doesn't guarantee the same freshness or quality across store types.
- Basket quantities are illustrative assumptions.

**Interview one-liner**
"I didn't stop at 'tomatoes rise 61% before CNY'. I tested it against a placebo window with no
festival in it, which showed tomatoes jump just as much in a quiet month, and I compared store types strictly
like-for-like, which showed wet markets are about 11% dearer than supermarkets, not cheaper."

## Phase 6: Forecast

**What I did**
- `src/forecast.py` forecasts the national weekly median price 8 weeks ahead for 5 items: chicken
  (standard, 1 kg), grade B eggs (30), rice (Cap Rambutan 5%, 10 kg), Indian big onion (1 kg) and
  red chilli (1 kg). It writes `data/marts/forecast_accuracy.csv` and `forecast_item_week.csv`.
- Four models: **naive** (next weeks = this week), **seasonal naive** (= same week last year, the
  baseline the project plan asked for), **ETS** with a damped trend, and **Holt-Winters** (damped trend +
  yearly seasonality), all from statsmodels.
- **Backtest:** pretend it's each week of the last year (52 starting points), forecast 8 weeks,
  compare with what really happened. Score = MAPE (on average, how many % off).
- **Only complete weeks count as actual prices:** the newest week and any other short weeks at
  the end of the table (fewer than 7 days of data across all items) are left out, so forecasts are
  never scored against half a week.
- **80% band:** from each model's own backtest errors at that horizon ("8 times out of 10, the real
  price was inside this range"). It needs no statistical assumptions and it corrects for any
  model that tends to be too high or too low.
- The daily GitHub job re-runs the forecast whenever the weekly prices change. `tests/test_forecast.py`
  adds 5 tests (50 in total).

**Results (backtest over the last 52 weeks, average of 1 to 8 weeks ahead)**
| Item | Naive | Seasonal naive | ETS | Holt-Winters | Best |
|---|---|---|---|---|---|
| Chicken | **4.45%** | 7.90% | 4.45% | 6.35% | naive (ETS ties) |
| Eggs, grade B | 8.81% | **6.55%** | 9.40% | 8.47% | seasonal naive |
| Rice 10 kg | **0.63%** | 5.24% | 0.77% | 1.67% | naive |
| Big onion | **4.91%** | 34.31% | 5.09% | 7.71% | naive |
| Red chilli | 14.92% | **10.10%** | 15.26% | 12.50% | seasonal naive |

**Being honest about it**
- **ETS did not beat the baselines for any item.** For chicken it ties with naive; for the rest it
  is slightly worse. Week-to-week prices are sticky, so "next week = this week" is very hard to beat.
- **Eggs and chilli have a real yearly pattern.** Eggs dip every April to May (RM 10.50 in 2025,
  RM 10.04 in 2026) and chilli peaks every December to January, so "same week last year" wins over
  8 weeks. But 1 to 2 weeks ahead, naive is better for every item (e.g. eggs: 2.5% vs 6.5% error
  1 week ahead).
- **Big onion has no yearly pattern:** last year's price is 34% off on average.
- Rice is barely forecastable because it barely moves (under 1% error).
- So the practical recommendation is: use naive for the next 1 to 2 weeks, and seasonal naive for
  eggs and chilli further out. The dashboard shows all models with the winner marked.

**Interview one-liner**
"I backtested ETS and Holt-Winters against naive and seasonal-naive baselines over 52 forecast
origins, and reported honestly that the fancy models didn't win: prices are sticky, and the only
real signal was a yearly pattern in eggs and chillies."

## Phase 7 (alternative): Streamlit web dashboard

**Why:** Power BI needs Windows and a licence to publish a public link. A recruiter should be able
to click one link and use the dashboard, so the same views were also built as a free web app.
Brief written first: `docs/handover-phase7-alternative.md`.

**What I did**
- `app/streamlit_app.py`: six tabs. Overview (KPI cards, caveat, basket trend since 2022 with
  festival lines, headline findings), Basket Builder, Festive Spikes, Store Types, East vs West,
  Forecast. Source and licence footer on every page.
- **Basket Builder** is the centrepiece: start from a preset basket or an empty one, add any of the
  ~340 currently priced items with any quantity, and the app prices it in every state (map +
  ranking) and district (10 cheapest and 10 dearest), then compares two districts item by item.
- The custom basket is real **SQL at click time**: `app/sql/basket_by_district.sql` runs in DuckDB
  over `item_district_week` (2.2M rows) in well under a second. Same rules as the insights:
  median of weekly medians, enough weeks, and only places that price every item.
- Headline findings on the Overview are **recomputed from the nightly tables**, not typed in, so
  the page never goes out of date.
- `app/app_data.py` loads data: small CSVs from git, the 3 big parquet tables from the nightly
  GitHub release (re-downloaded when over 12 hours old). About 20 MB in total.
- Map: state boundaries from DOSM's open geodata, simplified to 260 KB
  (`data/reference/malaysia_states.geojson`). There's no district map on purpose: 39 of the 169
  PriceCatcher "districts" aren't official districts (KL is split by parliamentary seat), so a
  district map would be wrong or patchy. Districts get a ranked bar chart instead.
- `tests/test_app.py` (10 tests): the app's basket costs match `insight_basket_*_quarter.csv`
  to the cent for all 3 baskets at state and district level; baskets are only costed where every
  item is priced; state names match the map; data stays under 100 MB; every tab renders without
  an error (Streamlit's AppTest). They skip in the nightly job, which doesn't install Streamlit.

**A bug the tests caught:** the first version summed basket costs in pandas (floating point) and
one state came out 1 sen off the insight table. Summing as DECIMAL inside the SQL fixed it. A
second one: the app first preferred my laptop's parquet files, which were 10 days older than the
committed CSVs, so pages disagreed. Now it always uses the release copy from the same nightly run.

**How to run:** `.\.venv\Scripts\streamlit.exe run app\streamlit_app.py`, then open
http://localhost:8501.

**Interview one-liner**
"Alongside Power BI I shipped a public Streamlit version where you build any basket and DuckDB
prices it across 169 districts from 2.2 million weekly rows at click time, with a test that pins
the app's numbers to the published analysis to the cent."

## Repo polish and security hardening

**What changed.** The GitHub repo now has the files a professional project is expected to have
(`SECURITY.md`, `CONTRIBUTING.md`, issue and pull-request templates, `CODEOWNERS`, Dependabot),
a second workflow that runs the tests on every pull request, and several layers of protection.

**Why, in plain language.**
- *GitHub Actions are code that runs with access to the repo.* So each workflow gets no
  permissions by default, and only the nightly job can write. Actions are pinned to an exact
  commit hash instead of a tag like `v4`, because a tag can be moved to point at different code;
  a hash can't. Dependabot bumps the pins weekly.
- *Pinned library versions* (`==` instead of `>=`) mean the nightly job, my laptop and the web
  app all run the same code, and an update only arrives through a Dependabot PR that the tests
  check first.
- *SQL injection.* The app never builds SQL from visitor input: the queries are fixed `.sql`
  files and the visitor's choices go in as parameters (`$item_codes`), which DuckDB treats as
  values, never as SQL. The data layer also re-validates inputs (allowed periods, whole-number
  item codes, sane quantities, a basket-size cap) as a second check.
- *Sandboxed database.* After loading, the app's DuckDB can only read the summary-table folder,
  can't reach the internet, has a 1 GB memory and 2-thread cap, and its settings are locked.
  Even a bug that let odd SQL through couldn't read other files or exhaust the server.
- *Denial of service.* The free Streamlit host handles network floods; I can't put a firewall
  in front of it. What I can control is cost per request: small pre-aggregated tables, cached
  answers (with a cap on cache size so memory can't balloon), and capped DuckDB resources.
- *GitHub settings* (done in the web UI/API, not files): secret scanning with push protection,
  Dependabot alerts, private vulnerability reporting, CodeQL, and a rule that stops `main`
  being force-pushed or deleted. Requiring pull requests on `main` was left off on purpose,
  because the nightly job pushes the updated tables straight to `main`.

**Interview line:** "I treated the pipeline like production: least-privilege CI, pinned
dependencies, parameterised SQL and a sandboxed query engine, and I can explain which risks the
hosting platform covers and which ones I had to."

### Redesign: a cleaner, product-style look

The first version looked like a default Streamlit app. The redesign follows a modern SaaS
landing-page style (light grey page, white cards with hairline borders, big tight headings, one
orange accent), with frosted-glass buttons in the style of iOS instead of solid orange ones.

- *Where the styling lives.* Colours and the Geist font are in `.streamlit/config.toml` (the
  official theme options). Everything Streamlit has no option for (cards, the pill navigation,
  glass buttons, the hero) is in `app/style.css`. Streamlit gives any element with a `key` the
  CSS class `st-key-<key>`, so `st.container(key="card_map")` becomes a styled card without
  hacks. One gotcha: the CSS is sanitised before it's added to the page, and a `<` anywhere in
  it (even in a comment) makes the whole stylesheet silently disappear.
- *Lazy tabs.* The tabs now only run the page you have open (`on_change="rerun"`), so the first
  load is quicker, and the open page is kept in the URL (`?page=Forecast`), so a link can go
  straight to one page. The hero buttons switch tabs by setting the tab's value in session state.
- *Charts* use one Plotly template that matches the page (same font, faint grid, no background),
  so they sit inside the cards instead of looking pasted in.

### Colour palette: nasi lemak, not orange

The bright orange accent was tiring to look at, so the whole app now uses a muted palette taken
from a plate of nasi lemak: banana leaf green (`#3D7A57`) as the main accent, sambal red
(`#C4553D`), egg yolk (`#E0A43A`), kacang brown (`#A97C50`) and timun green (`#8DBB96`), on a
coconut-rice cream page (`#F7F3EA`) with warm-white cards. Text is a dark leaf-charcoal instead
of pure black, which lowers the contrast glare without hurting readability.
Colours carry meaning consistently: **green = cheaper, sambal red = dearer or rising** (maps,
rankings, East vs West, festive rises). Long item names are shortened on chart axes (the full
name is in the hover box), so the bars get most of the width.

### Phone version and fresher data

- *Why the date lagged.* The refresh was scheduled once a day at 10 pm, but GitHub starts
  scheduled jobs late when its servers are busy: in practice the job ran 7 to 15 hours late and
  once skipped a day. It now runs four times a day (Malaysia time 9 pm, 3 am, 9 am, 3 pm). A run
  with no new data downloads nothing and commits nothing, so the extra runs cost almost nothing.
  PriceCatcher itself publishes each day's prices the next day, so "prices up to yesterday" is
  as fresh as it gets.
- *Tabs that "didn't work" on a phone.* They did switch pages, but the browser kept your scroll
  position, so from halfway down one page you landed halfway down the next and it looked like
  nothing happened. A small script now scrolls back to the top whenever you switch pages.
- *Phone layout.* The app reads the browser's User-Agent header to tell a phone from a desktop
  (phone browsers include "Mobi"). Only on phones: charts can't be dragged or zoomed (so swiping
  scrolls the page, and tapping still shows the numbers), shorter item names and legends, fewer
  bars per ranking, a horizontal map scale, festival names left off the trend chart, two stat
  tiles per row, full-width buttons, and a basket table without the note column. The desktop
  layout is unchanged.

## Daily update failing, 17 to 21 Dec 2026 (fixed)
Every run failed at the test step, for three unrelated reasons:
- The nightly job's library list (`requirements-pipeline.txt`) had no `pyarrow`, which newer tests need to write small parquet files. Added it.
- `sql/01_clean.sql` now collapses repeated shop-day rows (2022 files have about 20,600 of them), but the row-count test still expected every raw row. It now counts each (date, shop, item) once.
- The government's item lookup started writing units without a space (`10kg`, not `10 kg`). The basket file was updated and the test now ignores spaces in units.
