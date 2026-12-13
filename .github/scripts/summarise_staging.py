"""Summarise the outlier flags in data/staging/prices_clean.parquet as JSON.

Used by the "Preview numbers" workflow, which builds main and a pull request from the same raw
data. Run from the project folder:  python .github/scripts/summarise_staging.py out.json
"""

import json
import sys

import duckdb

CLEAN = "read_parquet('data/staging/prices_clean.parquet')"
GROUP = """CASE WHEN state IN ('Sabah', 'W.P. Labuan') THEN 'Sabah and Labuan'
                WHEN state = 'Sarawak' THEN 'Sarawak' ELSE 'Peninsular' END"""


def rows(sql: str) -> list[dict]:
    rel = duckdb.sql(sql)
    return [dict(zip(rel.columns, r)) for r in rel.fetchall()]


summary = {
    "by_region": rows(f"""
        SELECT {GROUP} AS area, COUNT(*) AS prices,
               SUM(is_outlier::INT) AS flagged,
               round(100 * AVG(is_outlier::INT), 2) AS flagged_pct,
               round(100 * AVG((is_outlier AND price_to_median > 1)::INT), 2) AS flagged_high_pct
        FROM {CLEAN} GROUP BY 1 ORDER BY 1"""),
    "east_items": rows(f"""
        SELECT item_code, any_value(item) AS item, COUNT(*) AS prices,
               round(100 * AVG(is_outlier::INT), 1) AS flagged_pct
        FROM {CLEAN} WHERE region = 'East Malaysia' AND item_known
        GROUP BY 1 HAVING COUNT(*) >= 500 ORDER BY flagged_pct DESC LIMIT 8"""),
    "by_year": rows(f"""
        SELECT year(date) AS year, COUNT(*) AS prices,
               COUNT(DISTINCT (date, premise_code, item_code)) AS shop_item_days
        FROM {CLEAN} GROUP BY 1 ORDER BY 1"""),
}
json.dump(summary, open(sys.argv[1], "w"), default=str, indent=1)
