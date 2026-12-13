"""Compare the summary tables built by main with those built by a pull request.

Used by the "Preview numbers" workflow. Prints a Markdown report.
    python .github/scripts/compare_marts.py BASE_DIR HEAD_DIR > preview.md
Each DIR is a project folder holding data/marts/ and staging_summary.json.
"""

import json
import sys
from pathlib import Path

import pandas as pd

BASE, HEAD = Path(sys.argv[1]), Path(sys.argv[2])
out: list[str] = []


def marts(folder: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(folder / "data" / "marts" / name)


def table(df: pd.DataFrame) -> None:
    out.append(df.to_markdown(index=False))
    out.append("")


out.append("## Preview: how the published numbers move with this pull request\n")
out.append("Both builds used the same raw data. Nothing was committed or published.\n")

# 1. Outlier flags
try:
    b = json.loads((BASE / "staging_summary.json").read_text())
    h = json.loads((HEAD / "staging_summary.json").read_text())
    reg = pd.DataFrame(b["by_region"]).merge(pd.DataFrame(h["by_region"]), on="area", suffixes=(" main", " PR"))
    out.append("### Prices flagged as outliers, by area\n")
    table(reg[["area", "prices main", "prices PR", "flagged_pct main", "flagged_pct PR", "flagged_high_pct main", "flagged_high_pct PR"]])
    ei = pd.DataFrame(b["east_items"]).merge(pd.DataFrame(h["east_items"]), on=["item_code", "item"], how="outer", suffixes=(" main", " PR"))
    out.append("### East Malaysia items most often flagged on main (500+ prices)\n")
    table(ei.sort_values("flagged_pct main", ascending=False).head(8))
except (FileNotFoundError, KeyError) as e:
    out.append(f"(Outlier summary not available: {e})\n")
try:
    yr = pd.DataFrame(b["by_year"]).merge(pd.DataFrame(h["by_year"]), on="year", suffixes=(" main", " PR"))
    out.append("### Clean price rows by year (rows vs distinct shop-item-days)\n")
    table(yr)
except (NameError, KeyError) as e:
    out.append(f"(Yearly row counts not available: {e})\n")

# 2. National weekly medians
k = ["item_code", "week_start"]
nb, nh = marts(BASE, "item_national_week.csv"), marts(HEAD, "item_national_week.csv")
m = nb.merge(nh, on=k, suffixes=("_b", "_h"))
chg = (m.median_price_h / m.median_price_b - 1).abs() * 100
out.append("### National weekly medians (item_national_week)\n")
out.append(f"- Rows: {len(nb):,} on main, {len(nh):,} with this PR, {len(m):,} in both.")
out.append(f"- Medians that changed: {100 * (chg > 0).mean():.1f}%. Median change {chg.median():.2f}%, "
           f"95th percentile {chg.quantile(0.95):.2f}%, largest {chg.max():.1f}%.\n")

# 3. East vs West
ewb, ewh = marts(BASE, "insight_east_west_item.csv"), marts(HEAD, "insight_east_west_item.csv")
out.append("### East vs West (insight_east_west_item)\n")
out.append(f"- Items compared: {len(ewb)} on main, {len(ewh)} with this PR.")
out.append(f"- Median East gap: {ewb.east_gap_pct.median():.1f}% on main, {ewh.east_gap_pct.median():.1f}% with this PR.")
out.append(f"- Items dearer in the East: {(ewb.east_gap_pct > 0).mean() * 100:.0f}% on main, "
           f"{(ewh.east_gap_pct > 0).mean() * 100:.0f}% with this PR.\n")
ew = ewb[["item_code", "item", "east_gap_pct"]].merge(ewh[["item_code", "east_gap_pct"]], on="item_code", how="outer", suffixes=(" main", " PR"))
ew["move"] = ew["east_gap_pct PR"] - ew["east_gap_pct main"]
out.append("Biggest moves:\n")
table(ew.reindex(ew["move"].abs().sort_values(ascending=False).index).head(10))

# 4. Store-type premium
sb, sh = marts(BASE, "insight_storetype_premium.csv"), marts(HEAD, "insight_storetype_premium.csv")
s = sb.merge(sh, on=["item_group", "premise_type"], how="outer", suffixes=(" main", " PR"))
out.append("### Store-type premium vs supermarkets (All items)\n")
table(s[s.item_group == "All items"][["premise_type", "median_premium_pct main", "median_premium_pct PR", "pairs main", "pairs PR"]])

# 5. Baskets, latest complete week
bb, bh = marts(BASE, "basket_cost_national_week.csv"), marts(HEAD, "basket_cost_national_week.csv")
wk = sorted(set(bb.week_start) & set(bh.week_start))[-2]  # the newest week is still being collected
bm = bb[bb.week_start == wk].merge(bh[bh.week_start == wk], on=["basket", "week_start"], suffixes=(" main", " PR"))
out.append(f"### National basket cost, week of {wk}\n")
table(bm[["basket", "basket_cost main", "basket_cost PR"]])

# 6. Festive rises
fb, fh = marts(BASE, "insight_festive_rise.csv"), marts(HEAD, "insight_festive_rise.csv")
out.append("### Festive rises (insight_festive_rise)\n")
cnt = fb.groupby("festival").size().rename("rows main").to_frame().join(fh.groupby("festival").size().rename("rows PR"), how="outer")
table(cnt.reset_index())
f = fb.merge(fh, on=["festival", "item_code", "item"], how="outer", suffixes=(" main", " PR"))
f["move"] = (f["net_rise_pct PR"] - f["net_rise_pct main"]).abs()
out.append("Biggest moves in net rise (rise minus placebo):\n")
table(f.sort_values("move", ascending=False).head(10)[["festival", "item", "avg_rise_pct main", "avg_rise_pct PR", "placebo_rise_pct main", "placebo_rise_pct PR", "net_rise_pct main", "net_rise_pct PR"]])
if "median_peak_week main" in f:
    moved = (f["median_peak_week main"] != f["median_peak_week PR"]) & f["median_peak_week PR"].notna()
    out.append(f"- Rows whose median peak week changed: {int(moved.sum())} of {int(f['median_peak_week PR'].notna().sum())}.\n")
up = f[(f["avg_rise_pct main"] >= 5) | (f["avg_rise_pct PR"] >= 5)]
out.append("Items that rise 5% or more on average with either build (what docs/insights.md reports):\n")
cols = ["festival", "item"] + [f"{c} {b}" for c in ("avg_rise_pct", "placebo_rise_pct", "years_up_5pct", "years") for b in ("main", "PR")]
cols += [c for c in ("median_peak_week main", "median_peak_week PR", "years_peak_tied PR") if c in up]
table(up.sort_values(["festival", "avg_rise_pct PR"], ascending=[True, False])[cols])

# 7. Forecast accuracy
ab, ah = marts(BASE, "forecast_accuracy.csv"), marts(HEAD, "forecast_accuracy.csv")


def best(a: pd.DataFrame) -> pd.DataFrame:
    return a[a.is_best].groupby(["item_code", "item", "model"], as_index=False).mape.mean().round(2)


fa = best(ab).merge(best(ah), on=["item_code", "item"], how="outer", suffixes=(" main", " PR"))
out.append("### Forecast: best model and its mean MAPE over the 8 horizons\n")
table(fa)

print("\n".join(out))
