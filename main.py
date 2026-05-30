"""
HydroVerse AI — Deployment API
Slim FastAPI that serves preprocessed JSON from api_data/

Endpoints:
    GET /                          → health/info
    GET /districts                 → all districts with summary risk levels
    GET /districts/{name}          → hazard data + 60-day series
    GET /districts/{name}/forecast → 90-day tmax + precip forecast
    GET /summary                   → global metadata
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pathlib import Path
import json
import os

DATA_DIR = Path(__file__).parent / "api_data"

app = FastAPI(
    title="HydroVerse AI API",
    description="Climate Hazard Intelligence — Madhya Pradesh",
    version="1.0.0",
)

# CORS — allow your Vercel frontend (* for now, restrict later)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)


def _load_json(path: Path):
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Not found: {path.name}")
    with open(path) as f:
        return json.load(f)


@app.get("/")
def root():
    return {
        "service": "HydroVerse AI API",
        "version": "1.0.0",
        "status": "operational",
        "endpoints": [
            "/districts",
            "/districts/{name}",
            "/districts/{name}/forecast",
            "/summary",
        ],
    }


@app.get("/health")
def health():
    return {"status": "ok", "data_dir_exists": DATA_DIR.exists()}


@app.get("/districts")
def list_districts():
    """All districts with their current risk summary — used to render the map."""
    return _load_json(DATA_DIR / "districts.json")


@app.get("/districts/{name}")
def district_detail(name: str):
    """Full hazard summary + recent 60-day series for one district."""
    # Normalize: replace spaces with underscores? No, files keep spaces.
    safe = name.strip()
    path = DATA_DIR / "hazards" / f"{safe}.json"
    if not path.exists():
        raise HTTPException(404, f"District '{name}' not found")
    return _load_json(path)


@app.get("/districts/{name}/forecast")
def district_forecast(name: str):
    """Forecast tmax + precip for one district (up to 90 days)."""
    safe = name.strip()
    path = DATA_DIR / "forecasts" / f"{safe}.json"
    if not path.exists():
        raise HTTPException(404, f"Forecast for '{name}' not found")
    return _load_json(path)


@app.get("/summary")
def global_summary():
    return _load_json(DATA_DIR / "summary.json")


# Optional: pre-warm at startup so first request is fast
@app.on_event("startup")
def warmup():
    try:
        d = _load_json(DATA_DIR / "districts.json")
        print(f"[startup] loaded {len(d)} districts")
    except Exception as e:
        print(f"[startup] WARN: {e}")
