"""Tests for the Streamlit web app (app/).

1. The basket SQL in app/sql/ must give exactly the same costs as the published insight tables
   (sql/04_insights.sql), so the app and docs/insights.md never disagree.
2. Every tab of the app must render without an error (Streamlit's built-in AppTest runs the
   script headless, like a browser visit would).
"""

import sys
from pathlib import Path

import duckdb
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
sys.path.insert(0, str(APP_DIR))

# The nightly data job doesn't install the web-app libraries, so these tests skip there.
pytest.importorskip("streamlit")
pytest.importorskip("plotly")

import app_data  # noqa: E402

def _parquet_available() -> bool:
    """The big tables come from the GitHub release (or a local build if offline)."""
    try:
        for table in app_data.PARQUET_TABLES:
            app_data.parquet_path(table)
        return True
    except Exception:
        return False


needs_parquet = pytest.mark.skipif(not _parquet_available(), reason="big parquet marts unavailable")


def preset(name: str) -> tuple[tuple, tuple]:
    b = pd.read_csv(ROOT / "data/reference/baskets.csv")
    b = b[b["basket"] == name]
    return tuple(int(c) for c in b["item_code"]), tuple(float(q) for q in b["quantity"])


@needs_parquet
@pytest.mark.parametrize("level", ["state", "district"])
@pytest.mark.parametrize("basket", ["Nasi Lemak", "Student weekly", "Family weekly"])
def test_app_basket_matches_insight_tables(level, basket):
    codes, qty = preset(basket)
    costs = app_data.basket_costs(level, codes, qty, 13)
    ranking = app_data.basket_ranking(costs, level)

    expected = pd.read_csv(ROOT / f"data/marts/insight_basket_{level}_quarter.csv")
    expected = expected[expected["basket"] == basket]
    keys = ["state", "district"] if level == "district" else ["state"]
    merged = expected.merge(ranking, on=keys, how="outer", suffixes=("_sql", "_app"), indicator=True)

    assert (merged["_merge"] == "both").all(), "app and insight table cover different places"
    assert (merged["basket_cost_sql"].round(2) == merged["basket_cost_app"].round(2)).all()


@needs_parquet
def test_basket_only_costed_where_every_item_is_priced():
    codes, qty = preset("Family weekly")
    costs = app_data.basket_costs("district", codes, qty, 13)
    items_per_place = costs.groupby(["state", "district"])["item_code"].nunique()
    assert (items_per_place == len(codes)).all()


def test_state_names_match_the_map():
    import json
    geo = json.loads((ROOT / "data/reference/malaysia_states.geojson").read_text(encoding="utf-8"))
    map_states = {f["properties"]["state"] for f in geo["features"]}
    data_states = set(pd.read_csv(ROOT / "data/marts/dim_district.csv")["state"])
    assert data_states <= map_states


def test_app_data_is_small_enough_for_free_hosting():
    files = list((ROOT / "data/marts").glob("*.csv")) + [ROOT / "data/reference/malaysia_states.geojson"]
    if _parquet_available():
        files += [app_data.parquet_path(t) for t in app_data.PARQUET_TABLES]
    total_mb = sum(p.stat().st_size for p in files) / 1e6
    assert total_mb < 100, f"app data is {total_mb:.0f} MB"


@needs_parquet
def test_every_tab_renders_without_errors():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP_DIR / "streamlit_app.py"), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    assert len(at.tabs) == 6

    # Tabs are lazy (only the open page runs), so open each page, then switch its controls.
    def open_page(name):
        at.session_state["page"] = name
        at.query_params["page"] = name  # the page is also kept in the URL
        at.run()
        assert not at.exception, (name, at.exception)

    at.button(key="cta_basket").click().run()  # the hero button opens the Basket Builder
    assert at.session_state["page"] == "Basket Builder"
    at.radio(key="bb_preset").set_value("Family weekly").run()
    at.radio(key="bb_region").set_value("East Malaysia").run()
    open_page("Festive Spikes")
    at.radio(key="fs_festival").set_value("Chinese New Year").run()
    open_page("Store Types")
    at.selectbox(key="st_state").set_value("W.P. Kuala Lumpur").run()
    open_page("East vs West")
    open_page("Forecast")
    at.selectbox(key="fc_item").set_value(at.selectbox(key="fc_item").options[1]).run()
    assert not at.exception, at.exception


# --- Input limits and the locked-down database --------------------------------------------------

@pytest.mark.parametrize("args", [
    ("county", (1,), (1.0,), 13),                 # unknown level (it also picks the SQL file)
    ("state", (1,), (1.0,), 7),                   # period not offered by the app
    ("state", (), (), 13),                        # empty basket
    ("state", (1, 2), (1.0,), 13),                # codes and quantities don't line up
    ("state", ("1; DROP TABLE x",), (1.0,), 13),  # text where an item code belongs
    ("state", (1,), (0.0,), 13),                  # zero quantity
    ("state", (1,), (float("nan"),), 13),         # not a number
    ("state", (1,), (1e9,), 13),                  # absurd quantity
    ("state", tuple(range(app_data.MAX_BASKET_ITEMS + 1)), (1.0,) * (app_data.MAX_BASKET_ITEMS + 1), 13),
])
def test_basket_input_is_validated(args):
    with pytest.raises(ValueError):
        app_data.validate_basket(*args)


def test_only_app_sql_files_can_run():
    with pytest.raises(ValueError):
        app_data.run_sql("../../sql/01_clean.sql", {})


@needs_parquet
def test_database_cannot_reach_other_files_or_be_unlocked():
    con = app_data.connection().cursor()
    assert con.execute("SELECT COUNT(*) FROM item_state_week").fetchone()[0] > 0
    for sql in ["SELECT * FROM read_csv('README.md')",
                "SELECT * FROM read_parquet('https://example.com/x.parquet')",
                "SET enable_external_access = true"]:
        with pytest.raises(duckdb.Error):
            con.execute(sql)
