-- Monthly median price of ONE item in ONE district, split by store type.
-- Used by the Store-Type Premium page drill-down (item_premisetype_district_month, ~825k rows).
-- Parameters: $item_code, $state, $district

SELECT month, premise_type, median_price, n_shops, n_obs
FROM item_premisetype_district_month
WHERE item_code = $item_code
  AND state = $state
  AND district = $district
ORDER BY month, premise_type;
