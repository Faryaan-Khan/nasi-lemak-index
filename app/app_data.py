"""Data access for the Streamlit app.

Everything the app shows comes from the small summary tables in data/marts/, built nightly by the
pipeline (src/build.py). Two kinds of files:

* Small CSVs are committed to git, so they are always next to this file.
* Three bigger parquet tables are NOT in git (see .gitignore). They live on the GitHub release
  "data-latest", which the nightly job overwrites. If they aren't on disk (e.g. on Streamlit
  Cloud), they are downloaded once into a temp folder and refreshed when older than 12 hours.

Heavy questions (a custom basket over 2.2M district-week rows) are answered with DuckDB SQL from
the files in app/sql/, so the SQL stays readable and separate from the Python.
"""

from __future__ import annotations

import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import requests
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
MARTS = ROOT / "data" / "marts"
REFERENCE = ROOT / "data" / "reference"
SQL_DIR = Path(__file__).resolve().parent / "sql"

RELEASE_URL = "https://github.com/Faryaan-Khan/nasi-lemak-index/releases/download/data-latest/"
DOWNLOAD_DIR = Path(tempfile.gettempdir()) / "nasi-lemak-index-marts"
MAX_AGE_SECONDS = 12 * 60 * 60  # re-download release files older than this

# The big tables the app queries with SQL. DuckDB reads them straight from parquet.
PARQUET_TABLES = ["item_state_week", "item_district_week", "item_premisetype_district_month"]

# English labels for the Malay names in the government data.
ITEM_GROUPS = {
    "All items": "All items",
    "BARANGAN SEGAR": "Fresh produce",
    "BARANGAN KERING": "Dry goods",
    "BARANGAN BERBUNGKUS": "Packaged goods",
    "MINUMAN": "Drinks",
    "PRODUK KEBERSIHAN": "Household & hygiene",
    "SUSU DAN BARANGAN BAYI": "Milk & baby goods",
    "MAKANAN SIAP MASAK": "Ready-to-eat food",
    "BARANGAN KEDAI SERBANEKA": "Convenience-store goods",
}
STORE_TYPES = {
    "Hypermarket": "Hypermarket",
    "Pasar Raya / Supermarket": "Supermarket",
    "Pasar Mini": "Minimarket (pasar mini)",
    "Kedai Runcit": "Sundry shop (kedai runcit)",
    "Pasar Basah": "Wet market (pasar basah)",
}


# --- Files -----------------------------------------------------------------------------------

def parquet_path(table: str) -> Path:
    """Local path of a big parquet table, downloaded from the nightly release.

    The release copy is always used when it can be fetched: it comes from the same nightly run as
    the committed CSVs, so every page agrees. (A copy in data/marts/ from a local build can be
    days old.) If the download fails, e.g. offline, fall back to the last download or local build.
    """
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target = DOWNLOAD_DIR / f"{table}.parquet"
    is_fresh = target.exists() and time.time() - target.stat().st_mtime < MAX_AGE_SECONDS
    if is_fresh:
        return target
    try:
        response = requests.get(RELEASE_URL + target.name, timeout=120)
        response.raise_for_status()
        tmp = target.with_suffix(".part")
        tmp.write_bytes(response.content)
        tmp.replace(target)  # swap in only once the download is complete
        return target
    except requests.RequestException:
        for fallback in (target, MARTS / target.name):
            if fallback.exists():
                return fallback
        raise


@st.cache_resource(ttl=MAX_AGE_SECONDS, show_spinner="Loading price tables...")
def connection() -> duckdb.DuckDBPyConnection:
    """One in-memory DuckDB database with a view per big table (shared by all visitors)."""
    con = duckdb.connect()
    for table in PARQUET_TABLES:
        path = parquet_path(table).as_posix()
        con.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet('{path}')")
    return con


def run_sql(sql_file: str, params: dict) -> pd.DataFrame:
    """Run one of the .sql files in app/sql/ with named parameters ($name in the SQL)."""
    sql = (SQL_DIR / sql_file).read_text(encoding="utf-8")
    # cursor() gives each call its own handle on the shared database, which is thread-safe.
    return connection().cursor().execute(sql, params).df()


@st.cache_data(ttl=3600)
def csv(name: str, folder: str = "marts") -> pd.DataFrame:
    """Read a small committed CSV table (from data/marts or data/reference)."""
    base = MARTS if folder == "marts" else REFERENCE
    return pd.read_csv(base / f"{name}.csv")


# --- Lookups ---------------------------------------------------------------------------------

@st.cache_data(ttl=3600)
def items() -> pd.DataFrame:
    """Item lookup with a readable label, e.g. 'TOMATO (1kg)', and an English group name."""
    df = csv("dim_item").copy()
    df["label"] = df["item"].str.strip() + " (" + df["unit"].astype(str).str.strip() + ")"
    df["group"] = df["item_group"].map(ITEM_GROUPS).fillna(df["item_group"])
    return df


def item_label(item_code: int) -> str:
    lookup = items().set_index("item_code")["label"]
    return lookup.get(item_code, f"Item {item_code}")


@st.cache_data(ttl=3600)
def latest_complete_week() -> date:
    """The most recent complete week (the current week is still being collected)."""
    weeks = pd.to_datetime(csv("item_national_week")["week_start"])
    return (weeks.max() - timedelta(weeks=1)).date()


@st.cache_data(ttl=3600)
def recent_items(weeks: int = 13) -> pd.DataFrame:
    """Items priced nationally in recent weeks: the ones worth offering in the basket builder."""
    nat = csv("item_national_week")
    last = pd.Timestamp(latest_complete_week())
    recent = nat[pd.to_datetime(nat["week_start"]).between(last - timedelta(weeks=weeks - 1), last)]
    counts = recent.groupby("item_code")["n_shops"].median().rename("shops").reset_index()
    return counts.merge(items(), on="item_code").sort_values("label")


# --- Basket builder --------------------------------------------------------------------------

def period(weeks: int) -> dict:
    """SQL parameters for the last `weeks` complete weeks."""
    last = latest_complete_week()
    return {
        "first_week": last - timedelta(weeks=weeks - 1),
        "last_week": last,
        # same rule as the insights: at least 4 of 13 weeks (scaled for other periods)
        "min_weeks": max(1, round(weeks * 4 / 13)),
    }


@st.cache_data(ttl=3600, show_spinner="Pricing your basket in every state and district...")
def basket_costs(level: str, item_codes: tuple, quantities: tuple, weeks: int) -> pd.DataFrame:
    """Item-level prices for every state or district that prices the whole basket.

    level: "state" or "district". Returns one row per place x item; basket_cost is the place's
    total (summed exactly in SQL).
    """
    params = {"item_codes": list(item_codes), "quantities": [float(q) for q in quantities], **period(weeks)}
    df = run_sql(f"basket_by_{level}.sql", params)
    if df.empty:
        return df
    df["line_cost"] = df["line_cost"].astype(float)
    df["basket_cost"] = df["basket_cost"].astype(float)
    return df


@st.cache_data(ttl=3600)
def item_coverage(item_codes: tuple, weeks: int) -> pd.DataFrame:
    """Districts per region that price each basket item (explains an empty basket result)."""
    return run_sql("item_coverage.sql", {"item_codes": list(item_codes), **period(weeks)})


def basket_ranking(costs: pd.DataFrame, level: str) -> pd.DataFrame:
    """One row per place, cheapest first, with the RM and % gap above the cheapest."""
    keys = ["state", "district", "region"] if level == "district" else ["state", "region"]
    ranked = (costs.groupby(keys, as_index=False)
                   .agg(basket_cost=("basket_cost", "first"), min_shops=("min_shops", "min"))
                   .sort_values(["basket_cost"] + keys[:-1])
                   .reset_index(drop=True))
    cheapest = ranked["basket_cost"].min()
    ranked["rank"] = ranked.index + 1
    ranked["rm_above_cheapest"] = (ranked["basket_cost"] - cheapest).round(2)
    ranked["pct_above_cheapest"] = (100 * (ranked["basket_cost"] / cheapest - 1)).round(1)
    return ranked


# --- Store types -----------------------------------------------------------------------------

@st.cache_data(ttl=3600)
def storetype_items(state: str, district: str) -> pd.DataFrame:
    return run_sql("storetype_items.sql", {"state": state, "district": district})


@st.cache_data(ttl=3600)
def storetype_prices(item_code: int, state: str, district: str) -> pd.DataFrame:
    df = run_sql("storetype_prices.sql",
                 {"item_code": int(item_code), "state": state, "district": district})
    df["store_type"] = df["premise_type"].map(STORE_TYPES).fillna(df["premise_type"])
    return df
