# HydroVerse AI — Deployment Guide

Production-ready package for deploying the climate hazard dashboard on
**Vercel (frontend, free) + Render (backend, free)**.

## What's inside

```
deploy/
├── main.py                  # FastAPI backend (~70 lines, slim)
├── preprocess_data.py       # Converts heavy CSVs → tiny JSON (~884 KB total)
├── requirements.txt         # Only fastapi + uvicorn (fast cold starts on Render)
├── render.yaml              # Render service config
├── api_data/                # 884 KB — generated, commit this to git
│   ├── districts.json
│   ├── summary.json
│   ├── hazards/<district>.json   (51 files)
│   └── forecasts/<district>.json (51 files)
└── frontend/
    ├── index.html           # Live dashboard with fetch() to API
    └── vercel.json
```

## Architecture

```
Browser  ──fetch──►  hydroverse-api.onrender.com  ──reads──►  api_data/*.json
   │
   ▼
hydroverse-dashboard.vercel.app  (static HTML, served from Vercel CDN)
```

No GEE auth. No database. No worker queues. Just static JSON behind a thin FastAPI.

---

## Step 1 — Push backend to GitHub & deploy on Render

### 1a. Make a new git repo for the backend

```bash
cd deploy/
# api_data/ is already generated. If you ever update CSVs, re-run:
#   python preprocess_data.py
git init
git add main.py preprocess_data.py requirements.txt render.yaml api_data/
git commit -m "Initial deploy"

# Create a new repo on github.com first, then:
git remote add origin https://github.com/YOUR_USERNAME/hydroverse-api.git
git branch -M main
git push -u origin main
```

### 1b. Deploy on Render

1. Sign in at https://render.com (use GitHub login)
2. Click **New +** → **Web Service**
3. Connect the `hydroverse-api` GitHub repo you just pushed
4. Render will auto-detect `render.yaml`. Confirm these settings:
   - **Name**: `hydroverse-api`
   - **Runtime**: Python
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Plan**: Free
5. Click **Create Web Service**

First deploy takes ~2 minutes. You'll get a URL like:
```
https://hydroverse-api.onrender.com
```

### 1c. Verify it works

Open these in your browser:
- `https://hydroverse-api.onrender.com/` → service info
- `https://hydroverse-api.onrender.com/districts` → all 51 districts with risk
- `https://hydroverse-api.onrender.com/districts/Bhopal` → Bhopal hazard data
- `https://hydroverse-api.onrender.com/districts/Bhopal/forecast` → 90-day forecast

**Note on Render free tier:** the service spins down after 15 minutes of
inactivity. First request after sleep takes ~30 seconds (cold start). Subsequent
requests are instant.

---

## Step 2 — Push frontend to GitHub & deploy on Vercel

### 2a. Edit the API URL in the frontend

Open `frontend/index.html` and find this line near the top of the `<script>`:

```js
const API_BASE = window.API_BASE_URL || "https://hydroverse-api.onrender.com";
```

Change it to your actual Render URL if it's different.

### 2b. Push to GitHub

```bash
cd frontend/
git init
git add index.html vercel.json
git commit -m "Initial frontend"
git remote add origin https://github.com/YOUR_USERNAME/hydroverse-dashboard.git
git branch -M main
git push -u origin main
```

### 2c. Deploy on Vercel

1. Sign in at https://vercel.com (use GitHub login)
2. Click **Add New...** → **Project**
3. Import the `hydroverse-dashboard` repo
4. Framework Preset: **Other** (it's plain HTML)
5. Leave build settings empty
6. Click **Deploy**

In ~30 seconds you get:
```
https://hydroverse-dashboard.vercel.app
```

Open it. The dashboard fetches live from your Render backend.

---

## Step 3 — Updating data

When you re-run the climate pipeline and want fresh data live:

```bash
# 1. Copy fresh CSVs into deploy/exports/ (same structure as your local cri/exports/)
# 2. Re-run preprocessor
cd deploy/
python preprocess_data.py    # regenerates api_data/

# 3. Commit and push to backend repo
git add api_data/
git commit -m "Update hazard data $(date +%Y-%m-%d)"
git push

# Render auto-redeploys on push. Done.
```

Frontend doesn't need redeploy — it always fetches the latest JSON.

---

## Troubleshooting

**Frontend shows "API unreachable":**
- Render service might be sleeping (free tier). Wait 30s and refresh.
- Check the Render dashboard → Logs to see if the service crashed.
- Browser DevTools → Network tab → look at the `/districts` request, see status code.

**CORS error in console:**
- `main.py` already has `allow_origins=["*"]`. If you tightened it, add your
  Vercel domain to the list.

**District not found (404):**
- The CSV filenames in `exports/hazards/` may differ from what the frontend
  expects (e.g. `East Nimar` instead of `Khandwa`). The frontend has an
  `altMap` fallback in the map render function — add more entries there.

**Cold start too slow on Render:**
- Option A: Upgrade to Render Starter ($7/mo) — always warm.
- Option B: Set up a cron-job.org ping every 14 minutes to keep it alive.
- Option C: Move backend to Vercel Edge Functions (rewrite as serverless).

---

## Local dev

```bash
cd deploy/
pip install -r requirements.txt
uvicorn main:app --reload  # http://localhost:8000

# Then open frontend/index.html in browser, but first edit it:
# const API_BASE = "http://localhost:8000";
```

That's it.
