-- Items that a district has priced in at least two store types, so there's something to compare.
-- Feeds the item picker on the Store-Type Premium page. Parameters: $state, $district

SELECT item_code,
       COUNT(DISTINCT premise_type) AS store_types,
       COUNT(DISTINCT month)        AS months
FROM item_premisetype_district_month
WHERE state = $state
  AND district = $district
GROUP BY item_code
HAVING COUNT(DISTINCT premise_type) >= 2
ORDER BY store_types DESC, months DESC, item_code;
