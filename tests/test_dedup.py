"""Rule test for sql/01_clean.sql: repeated (date, shop, item) rows count once.

Runs without downloading anything: writes a few fake PriceCatcher rows to a temporary folder,
runs the real SQL there, and checks the clean table.

Run (PowerShell):  .\\.venv\\Scripts\\python.exe -m pytest tests\\test_dedup.py
"""

import os
import shutil
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def test_repeated_rows_collapse_to_one(tmp_path):
    for sub in ("data/raw", "data/staging", "sql"):
        (tmp_path / sub).mkdir(parents=True)
    pd.DataFrame(
        {"item_code": [1], "item": ["TELUR AYAM GRED A"], "unit": ["10 biji"],
         "item_group": ["BARANGAN SEGAR"], "item_category": ["TELUR"]}
    ).to_parquet(tmp_path / "data/raw/lookup_item.parquet")
    pd.DataFrame(
        {"premise_code": [1, 2], "premise": ["A", "B"], "address": ["-", "-"],
         "premise_type": ["Pasar Mini", "Pasar Mini"], "state": ["Selangor", "Selangor"],
         "district": ["Petaling", "Petaling"]}
    ).to_parquet(tmp_path / "data/raw/lookup_premise.parquet")
    # 2022 files store date as a midnight timestamp. Shop 1 appears three times on the same day
    # (prices 5.0, 5.0, 6.0); shop 2 once.
    prices = pd.DataFrame(
        {"date": pd.to_datetime(["2022-08-01"] * 4), "premise_code": [1, 1, 1, 2],
         "item_code": [1, 1, 1, 1], "price": [5.0, 5.0, 6.0, 5.2]}
    )
    prices.to_parquet(tmp_path / "data/raw/pricecatcher_2022-08.parquet")
    shutil.copy(ROOT / "sql" / "01_clean.sql", tmp_path / "sql" / "01_clean.sql")
    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        con = duckdb.connect()
        con.execute((tmp_path / "sql" / "01_clean.sql").read_text(encoding="utf-8"))
        rows = con.execute(
            "SELECT premise_code, price FROM 'data/staging/prices_clean.parquet' ORDER BY premise_code"
        ).fetchall()
    finally:
        os.chdir(old)
    assert rows == [(1, 5.0), (2, 5.2)]
