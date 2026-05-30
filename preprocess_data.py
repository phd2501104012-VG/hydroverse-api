"""
Preprocessor — converts heavy hazard/forecast CSVs to lightweight JSON
for the deployed API. Run this once locally, commit the output to your repo.

Usage:
    python preprocess_data.py

Output:
    api_data/
      ├── districts.json          # list of all districts with overall risk
      ├── hazards/<district>.json # last 60 days of recent data per district
      ├── forecasts/<district>.json # 90-day forecast (tmax + precip) per district
      └── summary.json            # global summary stats
"""
import pandas as pd
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

# --- CONFIG ---
EXPORTS_DIR = Path("exports")  # adjust if running from different dir
OUT_DIR = Path("api_data")
HIST_START = datetime(1981, 1, 1)  # matches IMD config: start_year=1981
RECENT_DAYS = 60     # keep last 60 days of hazard data per district
FORECAST_DAYS = 90   # keep up to 90 days forecast

OUT_DIR.mkdir(exist_ok=True)
(OUT_DIR / "hazards").mkdir(exist_ok=True)
(OUT_DIR / "forecasts").mkdir(exist_ok=True)


def risk_from_class(cls: str) -> str:
    """Map IMD class names to High/Moderate/Low for frontend."""
    if pd.isna(cls):
        return "Low"
    cls = str(cls).lower()
    if cls in ("severe", "extreme", "very heavy", "heavy"):
        return "High"
    if cls in ("warning", "watch", "moderate"):
        return "Moderate"
    return "Low"


def overall_risk(d: dict) -> str:
    order = {"High": 3, "Moderate": 2, "Low": 1}
    m = max(order.get(d[k], 0) for k in ("flood", "heat", "drought", "agri"))
    return {3: "High", 2: "Moderate", 1: "Low"}[m]


def process_district_hazards(csv_path: Path) -> dict:
    """Extract recent N days + summary from a district hazard CSV."""
    df = pd.read_csv(csv_path, low_memory=False)
    n = len(df)

    # Synthesize dates: row 0 = HIST_START
    df["date"] = pd.date_range(HIST_START, periods=n, freq="D")

    recent = df.tail(RECENT_DAYS).copy()
    last30 = df.tail(30)

    # Summary card values (latest day + 30-day stats)
    latest = df.iloc[-1]
    summary = {
        "tmax_latest": _safe_float(latest.get("tmax_era5")),
        "precip_latest": _safe_float(latest.get("precip_era5")),
        "tmax_30d_avg": _safe_float(last30["tmax_era5"].mean()),
        "precip_30d_total": _safe_float(last30["precip_era5"].sum()),
        "tmax_anom_30d": _safe_float(last30["tmax_anom"].mean()),
        "precip_anom_30d_pct": _safe_float(last30["precip_anom"].mean() * 100),
        "flood": risk_from_class(last30["flood_class"].mode().iloc[0] if len(last30["flood_class"].mode()) else "Normal"),
        "heat": risk_from_class(last30["heatwave_class"].mode().iloc[0] if len(last30["heatwave_class"].mode()) else "Normal"),
        "drought": risk_from_class(last30["drought_class"].mode().iloc[0] if len(last30["drought_class"].mode()) else "Normal"),
        "agri": risk_from_class(last30["agri_class"].mode().iloc[0] if len(last30["agri_class"].mode()) else "Normal"),
    }
    summary["overall"] = overall_risk(summary)

    # Time series for charts (only useful columns, rounded to save space)
    series = []
    for _, r in recent.iterrows():
        series.append({
            "date": r["date"].strftime("%Y-%m-%d"),
            "tmax": _safe_round(r.get("tmax_era5"), 1),
            "tmin": _safe_round(r.get("tmin_era5"), 1),
            "precip": _safe_round(r.get("precip_era5"), 1),
            "tmax_anom": _safe_round(r.get("tmax_anom"), 2),
            "precip_anom_pct": _safe_round(r.get("precip_anom", 0) * 100, 1),
            "spi_3m": _safe_round(r.get("spi_3m"), 2),
            "tci": _safe_round(r.get("tci"), 2),
        })

    return {"summary": summary, "series": series}


def process_forecast(district: str, target: str) -> list:
    """Read forecast CSV for a district + target variable."""
    fpath = EXPORTS_DIR / "forecasts" / f"{district}_{target}_era5_forecast.csv"
    if not fpath.exists():
        return []
    df = pd.read_csv(fpath).head(FORECAST_DAYS)
    return [{
        "date": r["date"],
        "fc": _safe_round(r["forecast"], 1),
        "lo": _safe_round(r.get("lower"), 1),
        "hi": _safe_round(r.get("upper"), 1),
    } for _, r in df.iterrows()]


def _safe_float(v):
    try:
        if pd.isna(v):
            return None
        return float(v)
    except Exception:
        return None


def _safe_round(v, n=2):
    f = _safe_float(v)
    return None if f is None else round(f, n)


def main():
    hazard_files = sorted((EXPORTS_DIR / "hazards").glob("*_hazards.csv"))
    print(f"Found {len(hazard_files)} hazard files")

    districts_index = []

    for fp in hazard_files:
        district = fp.stem.replace("_hazards", "")
        print(f"  Processing {district}...", end=" ")
        try:
            haz = process_district_hazards(fp)

            tmax_fc = process_forecast(district, "tmax")
            precip_fc = process_forecast(district, "precip")

            # Write per-district files
            with open(OUT_DIR / "hazards" / f"{district}.json", "w") as f:
                json.dump(haz, f, separators=(",", ":"))

            with open(OUT_DIR / "forecasts" / f"{district}.json", "w") as f:
                json.dump({"tmax": tmax_fc, "precip": precip_fc}, f, separators=(",", ":"))

            districts_index.append({
                "name": district,
                **haz["summary"],
            })
            print("ok")
        except Exception as e:
            print(f"FAILED: {e}")

    # Write master index
    with open(OUT_DIR / "districts.json", "w") as f:
        json.dump(districts_index, f, indent=2)

    # Global summary
    summary = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "district_count": len(districts_index),
        "data_source": "ERA5 reanalysis + IMD + CHIRPS + MODIS (preprocessed)",
        "models": "XGBoost + LSTM Ensemble",
        "resolution": "0.25°",
        "horizon": f"{FORECAST_DAYS} days",
    }
    with open(OUT_DIR / "summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    # Size report
    total = sum(p.stat().st_size for p in OUT_DIR.rglob("*.json"))
    print(f"\nDone. Output: {OUT_DIR}/  ({total/1024:.1f} KB total)")
    print(f"Districts: {len(districts_index)}")


if __name__ == "__main__":
    main()
