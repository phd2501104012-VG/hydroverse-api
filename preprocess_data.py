"""
Enhanced preprocessor — derives full hazard forecasts from tmax + precip.
"""
import pandas as pd
import json
import numpy as np
from datetime import datetime
from pathlib import Path

EXPORTS_DIR = Path("exports")
OUT_DIR = Path("api_data")
HIST_START = datetime(1981, 1, 1)
RECENT_DAYS = 60
FORECAST_DAYS = 90

OUT_DIR.mkdir(exist_ok=True)
(OUT_DIR / "hazards").mkdir(exist_ok=True)
(OUT_DIR / "forecasts").mkdir(exist_ok=True)

HILLY = {"Dindori", "Mandla", "Anuppur", "Shahdol"}


def heatwave_thresholds(district):
    if district in HILLY:
        return 30.0, 3.0, 5.0, 35.0
    return 40.0, 4.5, 6.5, 47.0


def classify_heatwave_day(tmax_fc, tmax_normal, district):
    abs_t, dep_t, sev_dep, abs_sev = heatwave_thresholds(district)
    if pd.isna(tmax_fc):
        return "Normal", 0
    dep = tmax_fc - tmax_normal
    if tmax_fc >= abs_t and dep >= sev_dep:
        return "Severe Heatwave", 85
    if tmax_fc >= abs_sev:
        return "Severe Heatwave", 90
    if tmax_fc >= abs_t and dep >= dep_t:
        return "Heatwave", 65
    if tmax_fc >= abs_t:
        return "Hot", 40
    if dep >= dep_t:
        return "Elevated", 20
    return "Normal", 0


def classify_flood(p3):
    if p3 >= 200: return "Severe Flood", 90
    if p3 >= 124.5: return "Heavy", 65
    if p3 >= 64.5: return "Moderate", 35
    if p3 >= 15.6: return "Light Rain", 10
    return "Dry", 0


def classify_drought(spi):
    if spi <= -2: return "Extreme Drought", 90
    if spi <= -1.5: return "Severe Drought", 70
    if spi <= -1: return "Moderate Drought", 50
    if spi <= -0.5: return "Mild Drought", 25
    if spi >= 1: return "Wet", 0
    return "Normal", 5


def classify_agri(tmax_fc, precip_fc, soil):
    score = 0
    if tmax_fc >= 42: score += 40
    elif tmax_fc >= 38: score += 25
    elif tmax_fc >= 35: score += 10
    if precip_fc < 1: score += 30
    elif precip_fc < 5: score += 15
    if soil < 0.3: score += 20
    if score >= 70: return "Severe Stress", score
    if score >= 45: return "High Stress", score
    if score >= 25: return "Moderate Stress", score
    return "Low Stress", score


def get_clim_tmax(hazard_csv, dates):
    df = pd.read_csv(hazard_csv, low_memory=False)
    df["date"] = pd.date_range(HIST_START, periods=len(df), freq="D")
    df["doy"] = df["date"].dt.dayofyear
    train = df[df["date"] <= "2010-12-31"]
    doy = train.groupby("doy")["tmax_era5"].mean()
    return [float(doy.get(pd.to_datetime(d).dayofyear, doy.mean())) for d in dates]


def get_clim_tmin(hazard_csv, dates):
    df = pd.read_csv(hazard_csv, low_memory=False)
    df["date"] = pd.date_range(HIST_START, periods=len(df), freq="D")
    df["doy"] = df["date"].dt.dayofyear
    train = df[df["date"] <= "2010-12-31"]
    doy = train.groupby("doy")["tmin_era5"].mean()
    return [float(doy.get(pd.to_datetime(d).dayofyear, doy.mean())) for d in dates]


def process_forecast(district, tmax_csv, precip_csv, hazard_csv):
    tmx = pd.read_csv(tmax_csv).head(FORECAST_DAYS)
    prc = pd.read_csv(precip_csv).head(FORECAST_DAYS)
    dates = tmx["date"].tolist()
    tmax_fc = tmx["forecast"].tolist()
    tmax_lo = tmx["lower"].tolist()
    tmax_hi = tmx["upper"].tolist()
    precip_fc = [max(0, x) for x in prc["forecast"].tolist()]
    precip_lo = [max(0, x) for x in prc["lower"].tolist()]
    precip_hi = [max(0, x) for x in prc["upper"].tolist()]

    tmax_n = get_clim_tmax(hazard_csv, dates)
    tmin_n = get_clim_tmin(hazard_csv, dates)

    tmin_fc = []
    for i, t in enumerate(tmax_fc):
        diurnal = max(8.0, tmax_n[i] - tmin_n[i])
        tmin_fc.append(round(t - diurnal, 1))

    heatwave = []
    for i, t in enumerate(tmax_fc):
        cls, prob = classify_heatwave_day(t, tmax_n[i], district)
        heatwave.append({"date": dates[i], "class": cls, "prob": prob,
                         "departure": round(t - tmax_n[i], 2)})

    flood = []
    for i in range(len(dates)):
        p3 = sum(precip_fc[max(0, i-2):i+1])
        cls, prob = classify_flood(p3)
        flood.append({"date": dates[i], "class": cls, "prob": prob, "precip_3d": round(p3, 1)})

    df_hist = pd.read_csv(hazard_csv, low_memory=False)
    recent_p = df_hist["precip_era5"].tail(60).tolist()
    norm = df_hist["precip_era5"].rolling(30, min_periods=15).mean().mean()
    std = df_hist["precip_era5"].rolling(30, min_periods=15).std().mean()
    if std == 0 or pd.isna(std): std = 5.0

    drought = []
    win = list(recent_p)
    for i in range(len(dates)):
        win.append(precip_fc[i])
        if len(win) > 30: win.pop(0)
        spi = (np.mean(win) - norm) / max(std, 0.1)
        cls, prob = classify_drought(spi)
        drought.append({"date": dates[i], "class": cls, "prob": prob, "spi_proxy": round(spi, 2)})

    agri = []
    sw = list(recent_p)
    base = max(np.mean(recent_p[:14]) + 1, 1)
    for i in range(len(dates)):
        sw.append(precip_fc[i])
        if len(sw) > 14: sw.pop(0)
        soil = min(1.0, np.mean(sw) / base)
        cls, prob = classify_agri(tmax_fc[i], precip_fc[i], soil)
        agri.append({"date": dates[i], "class": cls, "prob": prob, "soil_moisture": round(soil, 2)})

    return {
        "tmax": [{"date": dates[i], "fc": round(tmax_fc[i], 1),
                  "lo": round(tmax_lo[i], 1), "hi": round(tmax_hi[i], 1),
                  "normal": round(tmax_n[i], 1)} for i in range(len(dates))],
        "tmin": [{"date": dates[i], "fc": tmin_fc[i],
                  "normal": round(tmin_n[i], 1)} for i in range(len(dates))],
        "precip": [{"date": dates[i], "fc": round(precip_fc[i], 1),
                    "lo": round(precip_lo[i], 1), "hi": round(precip_hi[i], 1)} for i in range(len(dates))],
        "heatwave": heatwave,
        "flood": flood,
        "drought": drought,
        "agri": agri,
    }


def risk_from_class(cls):
    if pd.isna(cls): return "Low"
    cls = str(cls).lower()
    if cls in ("severe", "extreme", "very heavy", "heavy"): return "High"
    if cls in ("warning", "watch", "moderate"): return "Moderate"
    return "Low"


def overall_risk(d):
    order = {"High": 3, "Moderate": 2, "Low": 1}
    m = max(order.get(d[k], 0) for k in ("flood", "heat", "drought", "agri"))
    return {3: "High", 2: "Moderate", 1: "Low"}[m]


def process_hazards(csv_path):
    df = pd.read_csv(csv_path, low_memory=False)
    df["date"] = pd.date_range(HIST_START, periods=len(df), freq="D")
    recent = df.tail(RECENT_DAYS)
    last30 = df.tail(30)
    latest = df.iloc[-1]

    summary = {
        "tmax_latest": _f(latest.get("tmax_era5")),
        "precip_latest": _f(latest.get("precip_era5")),
        "tmax_30d_avg": _f(last30["tmax_era5"].mean()),
        "precip_30d_total": _f(last30["precip_era5"].sum()),
        "tmax_anom_30d": _f(last30["tmax_anom"].mean()),
        "precip_anom_30d_pct": _f(last30["precip_anom"].mean() * 100),
        "flood": risk_from_class(last30["flood_class"].mode().iloc[0] if len(last30["flood_class"].mode()) else "Normal"),
        "heat": risk_from_class(last30["heatwave_class"].mode().iloc[0] if len(last30["heatwave_class"].mode()) else "Normal"),
        "drought": risk_from_class(last30["drought_class"].mode().iloc[0] if len(last30["drought_class"].mode()) else "Normal"),
        "agri": risk_from_class(last30["agri_class"].mode().iloc[0] if len(last30["agri_class"].mode()) else "Normal"),
    }
    summary["overall"] = overall_risk(summary)

    series = []
    for _, r in recent.iterrows():
        series.append({
            "date": r["date"].strftime("%Y-%m-%d"),
            "tmax": _r(r.get("tmax_era5"), 1),
            "tmin": _r(r.get("tmin_era5"), 1),
            "precip": _r(r.get("precip_era5"), 1),
            "tmax_anom": _r(r.get("tmax_anom"), 2),
            "precip_anom_pct": _r(r.get("precip_anom", 0) * 100, 1),
            "spi_3m": _r(r.get("spi_3m"), 2),
            "tci": _r(r.get("tci"), 2),
        })

    return {"summary": summary, "series": series}


def _f(v):
    try:
        if pd.isna(v): return None
        return float(v)
    except: return None


def _r(v, n=2):
    f = _f(v)
    return None if f is None else round(f, n)


def main():
    haz_files = sorted((EXPORTS_DIR / "hazards").glob("*_hazards.csv"))
    print(f"Processing {len(haz_files)} districts...")
    index = []
    for fp in haz_files:
        district = fp.stem.replace("_hazards", "")
        print(f"  {district}...", end=" ")
        try:
            haz = process_hazards(fp)
            tmax_csv = EXPORTS_DIR / "forecasts" / f"{district}_tmax_era5_forecast.csv"
            precip_csv = EXPORTS_DIR / "forecasts" / f"{district}_precip_era5_forecast.csv"
            if tmax_csv.exists() and precip_csv.exists():
                fc = process_forecast(district, tmax_csv, precip_csv, fp)
            else:
                fc = {"tmax": [], "tmin": [], "precip": [], "heatwave": [], "flood": [], "drought": [], "agri": []}
            with open(OUT_DIR / "hazards" / f"{district}.json", "w") as f:
                json.dump(haz, f, separators=(",", ":"))
            with open(OUT_DIR / "forecasts" / f"{district}.json", "w") as f:
                json.dump(fc, f, separators=(",", ":"))
            index.append({"name": district, **haz["summary"]})
            print("ok")
        except Exception as e:
            print(f"FAIL: {e}")
    with open(OUT_DIR / "districts.json", "w") as f:
        json.dump(index, f, indent=2)
    summary = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "district_count": len(index),
        "data_source": "ERA5 + IMD + CHIRPS + MODIS + CMIP6 + DICRA",
        "models": "XGBoost + LSTM Ensemble",
        "resolution": "0.25°",
        "horizon": f"{FORECAST_DAYS} days",
        "hazard_forecasts": ["heatwave", "flood", "drought", "agri"],
    }
    with open(OUT_DIR / "summary.json", "w") as f:
        json.dump(summary, f, indent=2)
    total = sum(p.stat().st_size for p in OUT_DIR.rglob("*.json"))
    print(f"\nDone: {total/1024:.1f} KB, {len(index)} districts")


if __name__ == "__main__":
    main()
