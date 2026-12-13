"""Rule tests for sql/01_clean.sql and sql/02_marts.sql on a tiny made-up dataset.

These run without downloading anything: each test writes a few fake PriceCatcher files to a
temporary folder, runs the real SQL there, and checks one rule.

Run (PowerShell):  .\\.venv\\Scripts\\python.exe -m pytest tests\\test_pipeline_rules.py
"""

import os
import shutil
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]

ITEMS = pd.DataFrame(
    {
        "item_code": [1, 2],
        "item": ["DAGING LEMBU TEMPATAN", "TELUR AYAM GRED A"],
        "unit": ["1kg", "10 biji"],
        "item_group": ["BARANGAN SEGAR", "BARANGAN SEGAR"],
        "item_category": ["DAGING", "TELUR"],
    }
)


def _premises() -> pd.DataFrame:
    rows = []
    for i in range(200):
        rows.append((1000 + i, f"Kedai {i}", "-", "Pasar Mini", "Selangor", "Petaling"))
    for i in range(40):
        rows.append((2000 + i, f"Kedai Sabah {i}", "-", "Pasar Mini", "Sabah", "Kota Kinabalu"))
    for i in range(5):
        rows.append((3000 + i, f"Kedai Sarawak {i}", "-", "Pasar Mini", "Sarawak", "Kuching"))
    return pd.DataFrame(rows, columns=["premise_code", "premise", "address", "premise_type", "state", "district"])


def _prices() -> pd.DataFrame:
    rows = []
    d = date(2026, 1, 6)  # a Tuesday
    # Item 1: 200 Peninsular shops around RM 10, 40 Sabah shops around RM 16 (real local prices),
    # 5 Sarawak shops at RM 16, and one Sabah typo at RM 1,600.
    for i in range(200):
        rows.append((d, 1000 + i, 1, 9.8 + 0.4 * (i % 5) / 4))
    for i in range(40):
        rows.append((d, 2000 + i, 1, 15.8 + 0.4 * (i % 5) / 4))
    for i in range(5):
        rows.append((d, 3000 + i, 1, 16.0))
    rows.append((d + timedelta(days=1), 2000, 1, 1600.0))
    # Item 2: shop 1000 priced on 7 days at RM 20; shops 1001-1003 priced once at RM 10.
    monday = date(2026, 1, 12)
    for k in range(7):
        rows.append((monday + timedelta(days=k), 1000, 2, 20.0))
    for shop in (1001, 1002, 1003):
        rows.append((monday, shop, 2, 10.0))
    df = pd.DataFrame(rows, columns=["date", "premise_code", "item_code", "price"])
    df["date"] = pd.to_datetime(df["date"])
    return df


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    work = tmp_path_factory.mktemp("pipeline")
    for sub in ("data/raw", "data/staging", "data/marts", "sql"):
        (work / sub).mkdir(parents=True)
    ITEMS.to_parquet(work / "data/raw/lookup_item.parquet")
    _premises().to_parquet(work / "data/raw/lookup_premise.parquet")
    _prices().to_parquet(work / "data/raw/pricecatcher_2026-01.parquet")
    for name in ("01_clean.sql", "02_marts.sql"):
        shutil.copy(ROOT / "sql" / name, work / "sql" / name)
    old = os.getcwd()
    os.chdir(work)
    try:
        con = duckdb.connect()
        for name in ("01_clean.sql", "02_marts.sql"):
            con.execute((work / "sql" / name).read_text(encoding="utf-8"))
    finally:
        os.chdir(old)
    return work


def _q(work: Path, sql: str) -> pd.DataFrame:
    clean = (work / "data/staging/prices_clean.parquet").as_posix()
    return duckdb.sql(sql.replace("CLEAN", f"read_parquet('{clean}')")).df()


def test_ordinary_east_malaysia_prices_are_not_outliers(built):
    df = _q(built, "SELECT * FROM CLEAN WHERE item_code = 1 AND state = 'Sabah' AND price < 100")
    assert len(df) == 40
    assert not df["is_outlier"].any()
    assert (df["outlier_scope"] == "region").all()


def test_typos_are_still_flagged_within_the_region(built):
    df = _q(built, "SELECT * FROM CLEAN WHERE item_code = 1 AND price = 1600")
    assert df["is_outlier"].all()


def test_thin_region_falls_back_to_national_limits(built):
    df = _q(built, "SELECT * FROM CLEAN WHERE item_code = 1 AND state = 'Sarawak'")
    assert (df["outlier_scope"] == "national").all()
    assert df["is_outlier"].all()  # RM 16 is far above the national RM 10 range


def test_peninsular_prices_unchanged_by_the_regional_rule(built):
    df = _q(built, "SELECT * FROM CLEAN WHERE item_code = 1 AND state = 'Selangor'")
    assert not df["is_outlier"].any()


def test_shop_priced_every_day_counts_once_in_the_weekly_median(built):
    nat = pd.read_csv(built / "data/marts/item_national_week.csv")
    row = nat[(nat.item_code == 2) & (nat.week_start == "2026-01-12")].iloc[0]
    assert row.n_obs == 10
    assert row.n_shops == 4
    assert row.median_price == 10.0  # median of the shops' medians (20, 10, 10, 10); was 20 over all prices
