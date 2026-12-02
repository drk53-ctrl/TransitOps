# TransitOps

TransitOps is a centralized Fleet & Transport Operations platform built with FastAPI, SQLAlchemy, Jinja2 Templates, and SQLite.

## Modules

- **Dashboard**: Real-time fleet KPIs, utilization, active trips, license & maintenance alerts, and expense breakdown.
- **Vehicle Management**: Registration, capacity, odometer, acquisition cost, availability, and status tracking.
- **Driver Management**: Driver profiles, license validity tracking (valid / expiring soon / expired), and safety scores/incident records.
- **Trip Management**: Trip creation, scheduling, dispatch, completion, cancellation, and business rule enforcement.
- **Maintenance**: Service records, overdue/upcoming maintenance alerts, and automatic vehicle availability locking.
- **Fuel Management**: Fuel logs, consumption stats, and automatic expense synchronization.
- **Expense Management**: Centralized tracking of fuel, tolls, maintenance, repairs, and other operational costs.
- **Reports & Analytics**: Fleet utilization, cost per km, fuel efficiency, net profit, and vehicle/fleet ROI.
- **User Management**: Role-based access control (`Admin`, `Manager`, `Staff`).

## Running Locally

```bash
pip install -r requirements.txt
uvicorn backend.main:app --reload
```

Open `http://127.0.0.1:8000` in your browser.

## Running Verification Tests

```bash
python -m unittest tests/test_transitops.py -v
```
