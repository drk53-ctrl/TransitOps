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
- `transitops.db` — Local SQLite database (ignored by Git and created or migrated at startup).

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

## Deploying to Render and GitHub Pages

### 1. Configure the existing Render backend

In the Render service's **Settings**, confirm the linked repository is `mhsatgit/TransitOps`, the branch is `main`, and the root directory is the repository root. Use these service settings:

| Setting | Value |
| --- | --- |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn backend.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/api/health` |

In **Environment**, retain your strong `SECRET_KEY` if one is already configured. Generate one if needed with `python -c "import secrets; print(secrets.token_urlsafe(32))"` and paste it directly into Render. Changing it invalidates existing sessions and OTPs. Set `ALLOWED_ORIGINS` to `https://mhsatgit.github.io` (omit the project path).

Choose an email provider:

- **Keep the Render Free plan.** Use `OTP_EMAIL_PROVIDER=resend`, `RESEND_API_KEY` (a sending API key), and `RESEND_FROM_EMAIL` (an address on your verified sending domain). See the [Resend sending API](https://resend.com/docs/api-reference/emails/send-email) and [domain setup](https://resend.com/docs/dashboard/domains/introduction).
- **Keep Gmail SMTP.** Use a paid Render web service. Set `OTP_EMAIL_PROVIDER=smtp`, `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USE_TLS=true`, `SMTP_USE_SSL=false`, `SMTP_USERNAME` (the sending Gmail address), and `SMTP_PASSWORD` (the Google App Password). `SMTP_FROM_EMAIL` defaults to your SMTP username. If a Blueprint manages a paid service, update its plan in `render.yaml` before syncing. [Render SMTP rules](https://render.com/articles/can-i-send-email-over-smtp-from-render) · [Google App Passwords](https://support.google.com/mail/answer/185833)

Use **Save only** while preparing the release. Render uses the settings on the next deploy. Enter real credentials directly in Render. For local development, copy `.env.example` to `.env` and fill in the values there. If you want local sessions to survive process restarts, give the local environment its own `SECRET_KEY`.

Render's default filesystem is ephemeral. SQLite users, fleet records, and OTPs can disappear on a redeploy or restart. Before deploying over a service with data you need, back up its database and plan its migration. For SQLite with a paid persistent disk, mount at `/var/data` and set `TRANSITOPS_DATABASE_URL=sqlite:////var/data/transitops.db`. Restore the existing data to that path if applicable. [Render persistent disks](https://render.com/docs/disks)

### 2. Configure GitHub Pages

In **Settings → Pages**, set **Source** to **GitHub Actions**. In **Settings → Secrets and variables → Actions → Variables**, set `BACKEND_API_URL` to the public HTTPS origin of the Render service. An existing repository secret named `BACKEND_API_URL` also works as a fallback. The workflow writes that URL to the public `config.js` and publishes only `frontend/pages/`. Keep `SMTP_PASSWORD`, `RESEND_API_KEY`, `SECRET_KEY`, and private database connection strings in the backend environment. [GitHub Pages workflows](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)

### 3. Review, push, and verify

Stop the local app and run these commands from the actual project checkout. Back up the SQLite database outside the checkout first. Rebasing the commit that untracks the database can remove the ignored working copy.

```powershell
$databaseBackup = Join-Path ([System.IO.Path]::GetTempPath()) ("transitops-{0}.db" -f [guid]::NewGuid())
Copy-Item -LiteralPath .\transitops.db -Destination $databaseBackup -ErrorAction Stop
git rm --cached -- transitops.db
git add -- .gitignore .env.example .github/workflows/deploy-pages.yml README.md render.yaml backend frontend tests
git diff --cached --check
git diff --cached --name-status
git check-ignore -- .env transitops.db
```

Check that the staged list shows the database as deleted and contains no real `.env` file. Review the staged source changes before pushing.

```powershell
git commit -m "Deploy email OTP password reset"
git fetch origin
git rebase origin/main
```

Once the rebase succeeds, restore the local database and push.

```powershell
Copy-Item -LiteralPath $databaseBackup -Destination .\transitops.db -ErrorAction Stop
git push origin main
```

Check the Pages workflow under **Actions** and the backend under **Render → Deploys**. If Render auto-deploy is off, use **Manual Deploy → Deploy latest commit**. Open the Render `/api/health` endpoint. On the Pages site, sign up with a test address you control, request an OTP, reset the password, and sign in with the new password. Confirm the old password and the used OTP are rejected. Check Render logs for email delivery errors.

Removing the database from the latest commit leaves older published snapshots in Git history. If any snapshot contained a real account, treat its email and password hash as exposed and reset the affected password. If a credential was published, revoke and replace it before handling Git history. [GitHub secret remediation](https://docs.github.com/en/code-security/tutorials/remediate-leaked-secrets/remediating-a-leaked-secret)
