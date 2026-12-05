-- How many districts price each basket item often enough in the period, per region.
-- Used to explain an empty Basket Builder result ("this item isn't sold in East Malaysia").
-- Parameters: $item_codes, $first_week, $last_week, $min_weeks

WITH priced AS (
    SELECT item_code, state, district, region
    FROM item_district_week
    WHERE week_start BETWEEN $first_week AND $last_week
      AND item_code IN (SELECT unnest($item_codes))
    GROUP BY ALL
    HAVING COUNT(*) >= $min_weeks
)
SELECT b.item_code,
       COUNT(p.district) FILTER (WHERE p.region = 'Peninsular Malaysia') AS peninsular_districts,
       COUNT(p.district) FILTER (WHERE p.region = 'East Malaysia')       AS east_districts
FROM (SELECT unnest($item_codes) AS item_code) AS b
LEFT JOIN priced AS p USING (item_code)
GROUP BY b.item_code
ORDER BY peninsular_districts + east_districts, b.item_code;
