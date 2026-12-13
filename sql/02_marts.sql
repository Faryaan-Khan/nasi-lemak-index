-- 02_marts.sql
-- Small aggregated tables ("marts") for Power BI and Streamlit, built from the clean table.
-- Run with:  .\.venv\Scripts\python.exe src\build.py   (after 01_clean.sql)
--
-- Rules used in every mart
--   * Only named items (item_known) and only prices NOT flagged as outliers.
--   * Medians, not means: one shop's typo can't drag a median around.
--   * One price per shop first: each shop's median for the week (or month), then the median
--     across shops. Shops are priced on different numbers of days (once to seven times a week),
--     and a plain median over every price let the shops priced most often count the most.
--   * A figure is only kept when at least 3 different shops back it (n_shops >= 3),
--     and every row carries its counts (n_obs = prices, n_shops = shops) so users can judge it.
--     median_price, p25_price and p75_price are taken over the shops' own medians.
--   * Text (item names, units, categories) lives in dim_item; marts keep item_code only, which
--     keeps them small. Join on item_code in Power BI.
--
-- Outputs (data/marts/)
--   dim_item.csv                                 item names, units, categories        (committed)
--   dim_district.csv                             state, district, region, shop counts (committed)
--   item_national_week.csv                       item x week, all Malaysia, since 2022 (committed)
--   item_state_week.parquet                      item x state x week                  (GitHub release)
--   item_district_week.parquet                   item x district x week               (GitHub release)
--   item_premisetype_district_month.parquet      item x store type x district x month (GitHub release)


-- Only the rows the marts are allowed to use.
CREATE OR REPLACE TEMP VIEW usable AS
SELECT *
FROM read_parquet('data/staging/prices_clean.parquet')
WHERE item_known
  AND NOT is_outlier;

-- The full history (2022 onwards, ~130M rows) is only needed for the national table, which feeds
-- the festive analysis and the forecast. The detailed state / district / store-type tables use
-- the most recent 104 weeks (2 years): enough for "where is it cheapest now", and it keeps the
-- build within a laptop's memory.
CREATE OR REPLACE TEMP VIEW recent AS
SELECT *
FROM usable
WHERE week_start > (SELECT MAX(week_start) FROM usable) - INTERVAL 104 WEEK;

-- One price per shop, item and week: the median of that shop's prices that week.
-- Built once and reused by the national, state and district tables. It also makes those tables
-- cheaper: counting shops becomes COUNT(*) instead of COUNT(DISTINCT premise_code).
-- Memory: this is tens of millions of groups over the full history, and a median keeps every
-- price of its group until the end. In one query it needed more than 20 GB of temporary disk on
-- a GitHub runner, so it is built in 4 slices of items (item_code modulo 4) with whole-number
-- keys only; state, district and region are joined afterwards from the shop lookup.
CREATE OR REPLACE TEMP TABLE shop_week (
    item_code INTEGER, premise_code INTEGER, week_start DATE, shop_price DOUBLE, n_prices BIGINT
);
INSERT INTO shop_week SELECT item_code, premise_code, week_start, median(price), COUNT(*)
FROM usable WHERE item_code % 4 = 0 GROUP BY ALL;
INSERT INTO shop_week SELECT item_code, premise_code, week_start, median(price), COUNT(*)
FROM usable WHERE item_code % 4 = 1 GROUP BY ALL;
INSERT INTO shop_week SELECT item_code, premise_code, week_start, median(price), COUNT(*)
FROM usable WHERE item_code % 4 = 2 GROUP BY ALL;
INSERT INTO shop_week SELECT item_code, premise_code, week_start, median(price), COUNT(*)
FROM usable WHERE item_code % 4 = 3 GROUP BY ALL;

CREATE OR REPLACE TEMP VIEW shop_week_recent AS
SELECT w.*, p.state, p.district, p.region
FROM shop_week AS w
JOIN read_parquet('data/staging/dim_premise.parquet') AS p USING (premise_code)
WHERE w.week_start > (SELECT MAX(week_start) FROM shop_week) - INTERVAL 104 WEEK;


-- 1. Item lookup (only items that actually have prices) --------------------------------
COPY (
    SELECT i.item_code, i.item, i.unit, i.item_group, i.item_category
    FROM read_parquet('data/staging/dim_item.parquet') AS i
    WHERE i.item_code IN (SELECT DISTINCT item_code FROM usable)
    ORDER BY i.item_code
) TO 'data/marts/dim_item.csv' (HEADER);


-- 2. District lookup ------------------------------------------------------------------
-- How many shops of each type were surveyed in each district (last 24 months).
COPY (
    SELECT state, district, region,
           COUNT(DISTINCT premise_code) AS shops,
           COUNT(DISTINCT premise_code) FILTER (WHERE premise_type = 'Hypermarket')              AS hypermarkets,
           COUNT(DISTINCT premise_code) FILTER (WHERE premise_type = 'Pasar Raya / Supermarket') AS supermarkets,
           COUNT(DISTINCT premise_code) FILTER (WHERE premise_type = 'Pasar Mini')               AS minimarkets,
           COUNT(DISTINCT premise_code) FILTER (WHERE premise_type = 'Pasar Basah')              AS wet_markets,
           COUNT(DISTINCT premise_code) FILTER (WHERE premise_type = 'Kedai Runcit')             AS sundry_shops
    FROM recent
    GROUP BY ALL
    ORDER BY state, district
) TO 'data/marts/dim_district.csv' (HEADER);


-- 3. National weekly median per item, full history (for festive spikes and the forecast) --
-- Built in two steps on purpose: asking for two COUNT(DISTINCT ...) in one query over ~130M rows
-- needed more than 20 GB of temporary disk on a 16 GB laptop. Each step alone takes ~1 minute.
CREATE OR REPLACE TEMP TABLE national_prices AS
SELECT item_code,
       week_start,
       round(median(shop_price), 2)     AS median_price,
       quantile_disc(shop_price, 0.25)  AS p25_price,  -- one of the shops' own medians (no interpolation), so results are identical on every computer
       quantile_disc(shop_price, 0.75)  AS p75_price,
       SUM(n_prices)                    AS n_obs,
       COUNT(*)                         AS n_shops
FROM shop_week
GROUP BY item_code, week_start
HAVING COUNT(*) >= 3;

CREATE OR REPLACE TEMP TABLE national_days AS
SELECT item_code, week_start,
       COUNT(DISTINCT date) AS n_days   -- < 7 means a partial or patchy week
FROM usable
GROUP BY ALL;

-- Thin weeks: some weeks were collected from far fewer shops than usual (e.g. ~12 shops in some
-- weeks since Sep 2025, against ~800 usually), so their median rests on a handful of shops.
-- usual_shops = the item's median shop count over all its weeks; is_thin = this week had under a
-- quarter of that. Thin weeks are kept and flagged, and left out of the festive and forecast numbers.
COPY (
    SELECT p.*, d.n_days,
           CAST(median(p.n_shops) OVER (PARTITION BY p.item_code) AS INTEGER) AS usual_shops,
           p.n_shops < 0.25 * median(p.n_shops) OVER (PARTITION BY p.item_code)  AS is_thin
    FROM national_prices AS p
    JOIN national_days AS d USING (item_code, week_start)
    ORDER BY item_code, week_start
) TO 'data/marts/item_national_week.csv' (HEADER);


-- 4. State weekly median per item (for the state map) --------------------------------------
COPY (
    SELECT item_code, state, region, week_start,
           round(median(shop_price), 2) AS median_price,
           SUM(n_prices)                AS n_obs,
           COUNT(*)                     AS n_shops
    FROM shop_week_recent
    GROUP BY item_code, state, region, week_start
    HAVING COUNT(*) >= 3
    ORDER BY item_code, state, week_start
) TO 'data/marts/item_state_week.parquet' (FORMAT PARQUET, COMPRESSION ZSTD);


-- 5. District weekly median per item (the main table: "where is it cheapest?") ----------
COPY (
    SELECT item_code, state, district, region, week_start,
           round(median(shop_price), 2) AS median_price,
           SUM(n_prices)                AS n_obs,
           COUNT(*)                     AS n_shops
    FROM shop_week_recent
    GROUP BY item_code, state, district, region, week_start
    HAVING COUNT(*) >= 3
    ORDER BY item_code, state, district, week_start
) TO 'data/marts/item_district_week.parquet' (FORMAT PARQUET, COMPRESSION ZSTD);


-- 6. Store-type monthly median per item and district (for the store-type premium) -------
-- Like-for-like comparison happens later: same item, same district, same month, different type.
-- One price per shop and month first (the median of its prices that month), as for the weeks.
COPY (
    WITH shop_month AS (
        SELECT item_code, premise_code, month,
               median(price) AS shop_price,
               COUNT(*)      AS n_prices
        FROM recent
        GROUP BY ALL
    )
    SELECT item_code, p.premise_type, p.state, p.district, p.region, month,
           round(median(shop_price), 2) AS median_price,
           SUM(n_prices)                AS n_obs,
           COUNT(*)                     AS n_shops
    FROM shop_month
    JOIN read_parquet('data/staging/dim_premise.parquet') AS p USING (premise_code)
    GROUP BY item_code, p.premise_type, p.state, p.district, p.region, month
    HAVING COUNT(*) >= 3
    ORDER BY item_code, state, district, month, premise_type
) TO 'data/marts/item_premisetype_district_month.parquet' (FORMAT PARQUET, COMPRESSION ZSTD);
