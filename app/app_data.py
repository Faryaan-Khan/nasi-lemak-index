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

import math
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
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

# Limits on what a visitor can ask for. The app's widgets already stay inside these, but the
# data layer checks again, so a bug or a hand-made request can't run an unbounded query.
LEVELS = ("state", "district")
PERIOD_WEEKS = (4, 13, 26)
MAX_BASKET_ITEMS = 200     # the item list has ~350 items; nobody needs more in one basket
MAX_QUANTITY = 10_000.0    # per item, after duplicate rows are added together
CACHE_ENTRIES = 500          # most distinct answers each cached function keeps in memory
DUCKDB_MEMORY_LIMIT = "1GB"  # Streamlit Community Cloud gives the whole app a few GB
DUCKDB_THREADS = 2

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
    """One in-memory DuckDB database with a view per big table (shared by all visitors).

    After the views exist, the database is locked down: it may only read the folders holding
    those parquet files (no other files, no internet), memory and threads are capped, and the
    settings can't be changed again. Visitors never type SQL (every query is a fixed .sql file
    with parameters), so this is a second line of defence, not the first.
    """
    con = duckdb.connect()
    folders = set()
    for table in PARQUET_TABLES:
        path = parquet_path(table)
        folders.add(path.parent.as_posix() + "/")
        # The table name and path come from this file, never from a visitor.
        con.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet('{path.as_posix()}')")
    con.execute("SET allowed_directories = $1", [sorted(folders)])
    con.execute("SET enable_external_access = false")
    con.execute(f"SET memory_limit = '{DUCKDB_MEMORY_LIMIT}'")
    con.execute(f"SET threads = {DUCKDB_THREADS}")
    con.execute("SET lock_configuration = true")
    return con


def run_sql(sql_file: str, params: dict) -> pd.DataFrame:
    """Run one of the .sql files in app/sql/ with named parameters ($name in the SQL).

    Values are always passed as parameters, never pasted into the SQL text, so they can't change
    what the query does (no SQL injection).
    """
    if sql_file not in {f.name for f in SQL_DIR.glob("*.sql")}:
        raise ValueError(f"unknown query file: {sql_file!r}")
    sql = (SQL_DIR / sql_file).read_text(encoding="utf-8")
    # cursor() gives each call its own handle on the shared database, which is thread-safe.
    return connection().cursor().execute(sql, params).df()


def csv(name: str, folder: str = "marts") -> pd.DataFrame:
    """Read a small committed CSV table (from data/marts or data/reference).

    The file's last-changed time is part of the cache key, so when a data update lands the app
    shows it on the next page load instead of up to an hour later.
    """
    if folder not in ("marts", "reference"):
        raise ValueError(f"unknown folder: {folder!r}")
    path = (MARTS if folder == "marts" else REFERENCE) / f"{name}.csv"
    return _read_csv(path.as_posix(), path.stat().st_mtime_ns)


@st.cache_data(ttl=3600, max_entries=CACHE_ENTRIES)
def _read_csv(path: str, mtime_ns: int) -> pd.DataFrame:
    return pd.read_csv(path)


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

def validate_basket(level: str, item_codes: tuple, quantities: tuple, weeks: int) -> None:
    """Reject a basket request outside the limits above (raises ValueError)."""
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}")
    if weeks not in PERIOD_WEEKS:
        raise ValueError(f"weeks must be one of {PERIOD_WEEKS}")
    if not 1 <= len(item_codes) <= MAX_BASKET_ITEMS or len(item_codes) != len(quantities):
        raise ValueError(f"a basket needs 1 to {MAX_BASKET_ITEMS} items, each with a quantity")
    if not all(isinstance(c, (int, np.integer)) and not isinstance(c, bool) for c in item_codes):
        raise ValueError("item codes must be whole numbers")
    if not all(math.isfinite(float(q)) and 0 < float(q) <= MAX_QUANTITY for q in quantities):
        raise ValueError(f"quantities must be above 0 and at most {MAX_QUANTITY:g}")


def period(weeks: int) -> dict:
    """SQL parameters for the last `weeks` complete weeks."""
    last = latest_complete_week()
    return {
        "first_week": last - timedelta(weeks=weeks - 1),
        "last_week": last,
        # same rule as the insights: at least 4 of 13 weeks (scaled for other periods)
        "min_weeks": max(1, round(weeks * 4 / 13)),
    }


@st.cache_data(ttl=3600, max_entries=CACHE_ENTRIES,
               show_spinner="Pricing your basket in every state and district...")
def basket_costs(level: str, item_codes: tuple, quantities: tuple, weeks: int) -> pd.DataFrame:
    """Item-level prices for every state or district that prices the whole basket.

    level: "state" or "district". Returns one row per place x item; basket_cost is the place's
    total (summed exactly in SQL).
    """
    validate_basket(level, item_codes, quantities, weeks)
    params = {"item_codes": list(item_codes), "quantities": [float(q) for q in quantities], **period(weeks)}
    df = run_sql(f"basket_by_{level}.sql", params)
    if df.empty:
        return df
    df["line_cost"] = df["line_cost"].astype(float)
    df["basket_cost"] = df["basket_cost"].astype(float)
    return df


@st.cache_data(ttl=3600, max_entries=CACHE_ENTRIES)
def item_coverage(item_codes: tuple, weeks: int) -> pd.DataFrame:
    """Districts per region that price each basket item (explains an empty basket result)."""
    validate_basket("district", item_codes, (1.0,) * len(item_codes), weeks)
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

@st.cache_data(ttl=3600, max_entries=CACHE_ENTRIES)
def storetype_items(state: str, district: str) -> pd.DataFrame:
    return run_sql("storetype_items.sql", {"state": state, "district": district})


@st.cache_data(ttl=3600, max_entries=CACHE_ENTRIES)
def storetype_prices(item_code: int, state: str, district: str) -> pd.DataFrame:
    df = run_sql("storetype_prices.sql",
                 {"item_code": int(item_code), "state": state, "district": district})
    df["store_type"] = df["premise_type"].map(STORE_TYPES).fillna(df["premise_type"])
    return df
