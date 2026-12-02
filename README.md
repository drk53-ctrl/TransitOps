# TransitOps

TransitOps is a centralized Fleet & Transport Operations platform built with FastAPI, SQLAlchemy, Jinja2 Templates, and SQLite.

Live Deployment: https://mhsatgit.github.io/TransitOps

## Modules

- **Dashboard**: Real-time fleet KPIs, utilization, active trips, license & maintenance alerts, and expense breakdown.
- **Vehicle Management**: Registration, capacity, odometer, acquisition cost, availability, and status tracking.
- **Driver Management**: Driver profiles, license validity tracking (`Valid`, `Expiring Soon`, `Expired`), and safety scores/incident records.
- **Trip Management**: Trip creation, scheduling, dispatch, completion, cancellation, and business rule enforcement.
- **Maintenance**: Service records, overdue/upcoming maintenance alerts, and automatic vehicle availability locking.
- **Fuel Management**: Fuel logs, consumption stats, and automatic expense synchronization.
- **Expense Management**: Centralized tracking of fuel, tolls, maintenance, repairs, and other operational costs.
- **Reports & Analytics**: Fleet utilization, cost per km, fuel efficiency, net profit, and vehicle/fleet ROI.
- **User Management**: Role-based access control (`Admin`, `Manager`, `Staff`).

## Project Structure

- `backend/` — FastAPI app (`backend/main.py`), SQLAlchemy models (`backend/model.py`), Pydantic schemas (`backend/schemas.py`), auth & RBAC (`backend/auth.py`), routes (`backend/routes/`), and business logic services (`backend/services/`).
- `frontend/` — Jinja2 HTML templates (`frontend/templates/`) and static CSS/JS (`frontend/static/`).
- `tests/` — End-to-end verification tests (`tests/test_transitops.py`).
- `.venv/` — Local Python virtual environment (ignored by Git).
- `transitops.db` — SQLite database at the repository root (auto-migrated on app startup).

## Setup (Virtual Environment)

Create and activate the virtual environment (`.venv` is already configured in `.vscode/settings.json`):

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

*(If PowerShell blocks script activation, you can run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` or invoke `.\.venv\Scripts\python.exe` directly without activating.)*

### Windows (CMD)

```cmd
python -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements.txt
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Running the Application

Recommended (auto-selects an open port if `8000` is already occupied on Windows):

```powershell
python run.py
```

Or invoke `uvicorn` directly (specify `--port 8001` if port `8000` is already in use):

```powershell
uvicorn backend.main:app --reload --port 8001
```

Without activating `.venv`:

```powershell
.\.venv\Scripts\python.exe run.py
```

Open the printed URL (e.g. `http://127.0.0.1:8000` or `http://127.0.0.1:8001`) in your browser. Interactive API docs are available at `/docs`.

## Running Verification Tests

```powershell
.\.venv\Scripts\python.exe -m unittest tests/test_transitops.py -v
```

## Deploying: Render (Backend) + GitHub Pages (Frontend)

Because GitHub Pages only serves static HTML/CSS/JS (not Jinja2 templates), the repository includes:
- `frontend/pages/` — Static SPA frontend that connects to the backend API using `API_BASE_URL` in `frontend/pages/config.js`.
- `.github/workflows/deploy-pages.yml` — GitHub Actions workflow that injects your Render URL from GitHub Secrets (`BACKEND_API_URL`) into `frontend/pages/config.js` and deploys to GitHub Pages.
- `render.yaml` — Render Web Service configuration for the FastAPI backend.

### 1. Deploy Backend to Render
1. Create a **New Web Service** on Render connected to this repository (or use the `render.yaml` Blueprint).
2. **Build Command**: `pip install -r requirements.txt`
3. **Start Command**: `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
4. **Environment Variables** on Render:
   - `SECRET_KEY`: any strong random string
   - `ALLOWED_ORIGINS`: your GitHub Pages origin, e.g. `https://<your-github-username>.github.io` (or `*`)
5. Note your Render URL, e.g. `https://transitops-backend.onrender.com`.

### 2. Add GitHub Secret & Deploy Frontend to GitHub Pages
1. In your GitHub repo, go to **Settings → Secrets and variables → Actions → New repository secret**.
2. Create secret **`BACKEND_API_URL`** with value `https://<your-render-service>.onrender.com` (no trailing slash needed).
3. Go to **Settings → Pages** and set **Source** to **GitHub Actions**.
4. Push to `main` (or run the **Deploy Frontend to GitHub Pages** workflow manually from the **Actions** tab).

