-- Cost of a basket in every district, over a chosen run of weeks.
-- Used by the Basket Builder page; DuckDB runs it on item_district_week (~2.2M rows) at click time.
--
-- Same rules as sql/04_insights.sql section 1, so the app and docs/insights.md agree:
--   * an item's price in a district = the median of its weekly median prices in the period
--   * the item needs at least $min_weeks weeks with a price, so one odd week can't decide it
--   * a district only gets a basket cost if EVERY item in the basket is priced there
--
-- Parameters (filled in by app/data.py):
--   $item_codes, $quantities   the basket, as two lists of the same length
--   $first_week, $last_week    the period (Mondays)
--   $min_weeks                 minimum weeks with a price per item

WITH basket AS (
    SELECT unnest($item_codes) AS item_code,
           unnest($quantities) AS quantity
),
item_price AS (
    SELECT d.item_code, d.state, d.district, d.region,
           median(d.median_price) AS price,
           COUNT(*)               AS weeks_priced,
           MIN(d.n_shops)         AS min_shops
    FROM item_district_week AS d
    WHERE d.week_start BETWEEN $first_week AND $last_week
      AND d.item_code IN (SELECT item_code FROM basket)
    GROUP BY ALL
    HAVING COUNT(*) >= $min_weeks
),
complete_places AS (          -- districts where every basket item has a price
    SELECT state, district
    FROM item_price
    GROUP BY ALL
    HAVING COUNT(*) = (SELECT COUNT(*) FROM basket)
)
SELECT p.state, p.district, p.region, p.item_code, b.quantity,
       p.price, p.weeks_priced, p.min_shops,
       CAST(p.price * b.quantity AS DECIMAL(12, 4)) AS line_cost,  -- DECIMAL: sums are exact
       round(SUM(CAST(p.price * b.quantity AS DECIMAL(12, 4))) OVER (PARTITION BY p.state, p.district), 2) AS basket_cost
FROM item_price AS p
JOIN basket AS b USING (item_code)
JOIN complete_places USING (state, district)
ORDER BY p.state, p.district, p.item_code;
