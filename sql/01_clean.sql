-- 01_clean.sql
-- Turns the raw PriceCatcher files into clean, analysis-ready tables in data/staging/.
-- Run it with:  .\.venv\Scripts\python.exe src\build.py
-- (paths are relative to the project folder; build.py runs from there)
--
-- Outputs
--   data/staging/dim_item.parquet      one row per item, tidy text
--   data/staging/dim_premise.parquet   one row per shop, tidy text + region
--   data/staging/prices_clean.parquet  one row per price, joined to item and shop, with outlier flags


-- 1. Items -----------------------------------------------------------------------------
-- Drop the placeholder row (item_code -1, no name) and trim stray spaces from every text column.
CREATE OR REPLACE TABLE dim_item AS
SELECT
    item_code,
    trim(item)          AS item,
    trim(unit)          AS unit,
    trim(item_group)    AS item_group,
    trim(item_category) AS item_category
FROM read_parquet('data/raw/lookup_item.parquet')
WHERE item_code > 0
  AND item IS NOT NULL;


-- 2. Shops (premises) ------------------------------------------------------------------
-- Drop the placeholder row (premise_code -1, "Unknown Premise", no state).
-- trim() fixes "Pasar Basah " (with a trailing space) so it groups with "Pasar Basah".
-- region splits Peninsular Malaysia from East Malaysia (Sabah, Sarawak, Labuan) for Phase 5.
CREATE OR REPLACE TABLE dim_premise AS
SELECT
    premise_code,
    trim(premise)      AS premise,
    trim(address)      AS address,
    trim(premise_type) AS premise_type,
    trim(state)        AS state,
    trim(district)     AS district,
    CASE WHEN trim(state) IN ('Sabah', 'Sarawak', 'W.P. Labuan')
         THEN 'East Malaysia' ELSE 'Peninsular Malaysia' END AS region
FROM read_parquet('data/raw/lookup_premise.parquet')
WHERE premise_code > 0
  AND state IS NOT NULL;


-- 2b. One price per shop, item and day ----------------------------------------------------
-- Some 2022 files repeat the same (date, shop, item) row, so one shop's price counted two or more
-- times. Repeats are collapsed to one row; if their prices differ, the median is kept.
-- Files from 2023 on have no repeats, so this changes nothing there.
-- Memory: this is one group per price (~130M), and a median keeps every price of its group, so
-- it is built in 8 slices of items (item_code modulo 8). In one query it ran out of temporary
-- disk on a GitHub runner. Negative item codes (the placeholder -1) give a negative remainder
-- and are left out here, as they are below anyway.
CREATE OR REPLACE TEMP TABLE raw_dedup (date DATE, premise_code INTEGER, item_code INTEGER, price DOUBLE);
INSERT INTO raw_dedup SELECT CAST(date AS DATE), premise_code, item_code, median(price)
FROM read_parquet('data/raw/pricecatcher_*.parquet') WHERE item_code % 8 = 0 GROUP BY ALL;
INSERT INTO raw_dedup SELECT CAST(date AS DATE), premise_code, item_code, median(price)
FROM read_parquet('data/raw/pricecatcher_*.parquet') WHERE item_code % 8 = 1 GROUP BY ALL;
INSERT INTO raw_dedup SELECT CAST(date AS DATE), premise_code, item_code, median(price)
FROM read_parquet('data/raw/pricecatcher_*.parquet') WHERE item_code % 8 = 2 GROUP BY ALL;
INSERT INTO raw_dedup SELECT CAST(date AS DATE), premise_code, item_code, median(price)
FROM read_parquet('data/raw/pricecatcher_*.parquet') WHERE item_code % 8 = 3 GROUP BY ALL;
INSERT INTO raw_dedup SELECT CAST(date AS DATE), premise_code, item_code, median(price)
FROM read_parquet('data/raw/pricecatcher_*.parquet') WHERE item_code % 8 = 4 GROUP BY ALL;
INSERT INTO raw_dedup SELECT CAST(date AS DATE), premise_code, item_code, median(price)
FROM read_parquet('data/raw/pricecatcher_*.parquet') WHERE item_code % 8 = 5 GROUP BY ALL;
INSERT INTO raw_dedup SELECT CAST(date AS DATE), premise_code, item_code, median(price)
FROM read_parquet('data/raw/pricecatcher_*.parquet') WHERE item_code % 8 = 6 GROUP BY ALL;
INSERT INTO raw_dedup SELECT CAST(date AS DATE), premise_code, item_code, median(price)
FROM read_parquet('data/raw/pricecatcher_*.parquet') WHERE item_code % 8 = 7 GROUP BY ALL;


-- 3. Monthly price statistics per item and region ---------------------------------------
-- For each item in each month: the median and the middle-50% range (Q1 to Q3). These decide
-- whether a single price looks wrong.
-- They are worked out separately for Peninsular Malaysia, Sabah with Labuan, and Sarawak.
-- With one national range, ordinary East Malaysia prices (local beef, fresh produce, which cost
-- more there because of transport) sat above the national limit and were flagged as typos,
-- far more often than Peninsular prices and nearly all on the high side. Leaving them out
-- pulled East Malaysia medians down and shrank the East vs West gap.
-- Labuan is grouped with Sabah because it is supplied mostly through Sabah.
-- When a region has fewer than 30 prices for an item in a month, its range is too unstable to
-- judge a price by, so the national range is used for that item and month instead.
CREATE OR REPLACE TEMP VIEW raw_prices AS
SELECT f.date, f.premise_code, f.item_code, f.price,
       CASE WHEN p.state IN ('Sabah', 'W.P. Labuan') THEN 'Sabah and Labuan'
            WHEN p.state = 'Sarawak'                 THEN 'Sarawak'
            ELSE 'Peninsular' END     AS outlier_region
FROM raw_dedup AS f                    -- one price per shop, item and day (section 2b)
JOIN dim_premise AS p
    ON f.premise_code = p.premise_code   -- the same shops the clean table keeps
WHERE f.item_code > 0;

CREATE OR REPLACE TABLE item_month_stats AS            -- national, the fallback
SELECT
    item_code,
    date_trunc('month', date)    AS month,
    quantile_cont(price, 0.25)   AS q1,
    median(price)                AS median_price,
    quantile_cont(price, 0.75)   AS q3,
    COUNT(*)                     AS n_obs
FROM raw_prices
GROUP BY ALL;

CREATE OR REPLACE TABLE item_region_month_stats AS
SELECT
    item_code,
    outlier_region,
    date_trunc('month', date)    AS month,
    quantile_cont(price, 0.25)   AS q1,
    median(price)                AS median_price,
    quantile_cont(price, 0.75)   AS q3,
    COUNT(*)                     AS n_obs
FROM raw_prices
GROUP BY ALL;


-- 4. Clean price table -------------------------------------------------------------------
-- Outlier rule (flag, never delete):
--   spread  = the larger of (Q3 - Q1) and 10% of the median
--   outlier = price below median - 3*spread, or above median + 3*spread
--   median, Q1 and Q3 are the item's figures for that month in the shop's region
--   (outlier_scope = 'region'), or nationally when the region had under 30 prices ('national').
-- Why the 10% floor: items with a controlled price (e.g. eggs) often have Q1 = Q3, so the plain
-- IQR is zero and even a 10-sen difference would be flagged. The floor stops that.
-- price_to_median helps spot typos: ~100 means a missing decimal point (RM 8245 instead of 82.45).
--
-- Rows whose item_code is not in the item lookup (~1.9%) are KEPT with item_known = false,
-- because we can't name those items but shouldn't pretend they don't exist.
COPY (
    WITH ref AS (
        SELECT
            f.*,
            (r.n_obs >= 30)                                          AS use_region,
            CASE WHEN r.n_obs >= 30 THEN r.median_price ELSE s.median_price END AS ref_median,
            CASE WHEN r.n_obs >= 30 THEN r.q3 - r.q1     ELSE s.q3 - s.q1     END AS ref_iqr
        FROM raw_prices AS f
        JOIN item_month_stats AS s
            ON f.item_code = s.item_code
           AND date_trunc('month', f.date) = s.month
        LEFT JOIN item_region_month_stats AS r
            ON f.item_code = r.item_code
           AND f.outlier_region = r.outlier_region
           AND date_trunc('month', f.date) = r.month
    )
    SELECT
        f.date,                                      -- already a DATE (2022 files store a midnight TIMESTAMP)
        CAST(date_trunc('week', f.date) AS DATE)  AS week_start,   -- weeks start on Monday
        CAST(date_trunc('month', f.date) AS DATE) AS month,
        f.premise_code,
        p.premise_type,
        p.state,
        p.district,
        p.region,
        f.item_code,
        i.item,
        i.unit,
        i.item_group,
        i.item_category,
        f.price,
        f.ref_median                         AS item_month_median,
        round(f.price / f.ref_median, 3)     AS price_to_median,
        (i.item_code IS NOT NULL)            AS item_known,
        (f.price < f.ref_median - 3 * greatest(f.ref_iqr, 0.10 * f.ref_median)
         OR f.price > f.ref_median + 3 * greatest(f.ref_iqr, 0.10 * f.ref_median))
                                             AS is_outlier,
        CASE WHEN f.use_region THEN 'region' ELSE 'national' END AS outlier_scope
    FROM ref AS f
    JOIN dim_premise AS p
        ON f.premise_code = p.premise_code                 -- drops placeholder shop -1 (156 rows, 2022-23) and
                                                           -- shops missing from the lookup (273 rows, 2024)
    LEFT JOIN dim_item AS i
        ON f.item_code = i.item_code                       -- keeps unknown items, flagged
                                                           -- (raw_prices already drops the 1 row in 2022 that
                                                           --  uses the placeholder item -1)
) TO 'data/staging/prices_clean.parquet' (FORMAT PARQUET, COMPRESSION ZSTD);


-- 5. Save the small dimension tables too ----------------------------------------------
COPY dim_item    TO 'data/staging/dim_item.parquet'    (FORMAT PARQUET);
COPY dim_premise TO 'data/staging/dim_premise.parquet' (FORMAT PARQUET);
