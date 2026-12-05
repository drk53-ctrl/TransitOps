import asyncio
import json
import os
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException
from starlette.requests import Request

BASE_DIR = Path(__file__).resolve().parent.parent


def make_request(path: str = "/", method: str = "GET", cookies: dict = None, headers: dict = None) -> Request:
    raw_headers = [(b"host", b"testserver")]
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        raw_headers.append((b"cookie", cookie_str.encode("utf-8")))
    if headers:
        for k, v in headers.items():
            raw_headers.append((k.lower().encode("utf-8"), v.encode("utf-8")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "headers": raw_headers,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    return Request(scope)


class TransitOpsVerificationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="transitops_test_")
        cls.test_db = Path(cls.tmpdir) / "test_transitops.db"
        os.environ["TRANSITOPS_DATABASE_URL"] = f"sqlite:///{cls.test_db.as_posix()}"

        from backend.database import SessionLocal
        from backend.main import app  # triggers create_all + ensure_schema_columns

        cls.app = app
        cls.SessionLocal = SessionLocal

    @classmethod
    def tearDownClass(cls):
        from backend.database import engine

        engine.dispose()
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_health_request_with_telemetry_logging(self):
        from opentelemetry import _logs

        messages = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        # Exercise FastAPI's logging path, which requires a configured provider.
        provider = Mock(spec=_logs.LoggerProvider)
        with patch.object(_logs, "get_logger_provider", return_value=provider):
            asyncio.run(self.app(make_request("/api/health").scope, receive, send))

        self.assertEqual(messages[0]["status"], 200)
        resp_headers = {k.lower(): v for k, v in messages[0]["headers"]}
        self.assertEqual(resp_headers.get(b"x-content-type-options"), b"nosniff")
        self.assertEqual(resp_headers.get(b"x-frame-options"), b"DENY")
        self.assertEqual(json.loads(messages[-1]["body"]), {"status": "ok", "service": "TransitOps"})

    def test_empty_database_pages_and_apis(self):
        from backend.auth import get_current_user_optional
        from backend.routes import (
            auth_routes,
            dashboard as dash_api,
            drivers as drivers_api,
            expenses as expenses_api,
            fuel as fuel_api,
            maintenance as maint_api,
            reports as reports_api,
            trips as trips_api,
            vehicles as vehicles_api,
            web,
        )
        from backend.schemas import UserCreate

        def req(path="/", method="GET", token=None):
            r = make_request(path, method, cookies={"access_token": token} if token else None)
            r.scope["router"] = self.app.router
            return r

        empty_tmp = tempfile.mkdtemp(prefix="transitops_empty_")
        empty_db_path = Path(empty_tmp) / "empty.db"

        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from backend.database import Base

        eng = create_engine(f"sqlite:///{empty_db_path.as_posix()}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=eng)
        EmptySession = sessionmaker(autocommit=False, autoflush=False, bind=eng)
        db = EmptySession()
        try:
            u = auth_routes.api_signup(
                UserCreate(email="firstadmin@transitops.test", password="Password123", role="Admin"),
                db=db,
            )
            tok = auth_routes.login_for_access_token(
                username="firstadmin@transitops.test", password="Password123", db=db
            )["access_token"]
            user = get_current_user_optional(req(token=tok), db)

            self.assertEqual(dash_api.dashboard(db=db, _=user)["summary"]["total_vehicles"], 0)
            self.assertEqual(reports_api.reports(db=db, _=user)["fleet_roi"], 0.0)
            self.assertEqual(expenses_api.expenses_summary(db=db, _=user)["total_expense"], 0.0)
            self.assertEqual(vehicles_api.get_vehicles(db=db, _=user), [])
            self.assertEqual(drivers_api.get_drivers(db=db, _=user), [])
            self.assertEqual(trips_api.get_trips(db=db, _=user), [])
            self.assertEqual(maint_api.get_maintenance(db=db, _=user), [])
            self.assertEqual(fuel_api.get_fuel_records(db=db, _=user), [])

            for resp in [
                web.dashboard_page(request=req("/dashboard", token=tok), db=db),
                web.vehicles_list_page(request=req("/vehicles", token=tok), db=db),
                web.drivers_list_page(request=req("/drivers", token=tok), db=db),
                web.trips_list_page(request=req("/trips", token=tok), db=db),
                web.create_trip_page(request=req("/trips/create", token=tok), db=db),
                web.maintenance_list_page(request=req("/maintenance", token=tok), db=db),
                web.fuel_list_page(request=req("/fuel", token=tok), db=db),
                web.expenses_list_page(request=req("/expenses", token=tok), db=db),
                web.reports_page(request=req("/reports", token=tok), db=db),
                web.users_list_page(request=req("/users", token=tok), db=db),
                web.profile_page(request=req("/profile", token=tok), db=db),
            ]:
                self.assertEqual(resp.status_code, 200)
        finally:
            db.close()
            eng.dispose()
            shutil.rmtree(empty_tmp, ignore_errors=True)

    def test_end_to_end_business_rules_rbac_and_templates(self):
        from backend.auth import get_current_user_optional, require_roles
        from backend.model import Driver, Expense, Fuel, Maintenance, Trip, User, Vehicle
        from backend.routes import (
            auth_routes,
            dashboard as dash_api,
            drivers as drivers_api,
            expenses as expenses_api,
            fuel as fuel_api,
            maintenance as maint_api,
            reports as reports_api,
            trips as trips_api,
            users as users_api,
            vehicles as vehicles_api,
            web,
        )
        from backend.schemas import (
            DriverCreate,
            ExpenseCreate,
            FuelCreate,
            MaintenanceCreate,
            TripCompleteRequest,
            TripCreate,
            UserCreate,
            VehicleCreate,
        )

        # Ensure app has URL routes for url_for('static', ...)
        def req(path="/", method="GET", token=None):
            r = make_request(path, method, cookies={"access_token": token} if token else None)
            r.scope["router"] = self.app.router
            return r

        db = self.SessionLocal()
        try:
            # 1. Freshly reset DB starts with empty users table
            existing_users = db.query(User).all()
            self.assertEqual(len(existing_users), 0)

            # 2. First signup bootstraps Admin; subsequent public signups are forced to Staff
            resp_admin = auth_routes.signup(
                request=req("/auth/signup", "POST"),
                email="admin1@transitops.test",
                password="Password123",
                role="Staff",
                full_name="Test Admin",
                db=db,
            )
            self.assertEqual(resp_admin.status_code, 303)

            resp_staff = auth_routes.signup(
                request=req("/auth/signup", "POST"),
                email="staff1@transitops.test",
                password="Password123",
                role="Admin",  # Attempted privilege escalation must be ignored
                full_name="Test Staff",
                db=db,
            )
            self.assertEqual(resp_staff.status_code, 303)

            admin_tok = auth_routes.login_for_access_token(
                username="admin1@transitops.test", password="Password123", db=db
            )["access_token"]
            admin_user = get_current_user_optional(req(token=admin_tok), db)
            self.assertEqual(admin_user.role, "Admin")

            # Admin creates Manager user via User Management API
            mgr_created = users_api.create_user(
                UserCreate(
                    email="mgr1@transitops.test",
                    password="Password123",
                    role="Manager",
                    full_name="Test Manager",
                ),
                db=db,
                _=admin_user,
            )
            self.assertEqual(mgr_created.role, "Manager")

            staff_tok = auth_routes.login_for_access_token(
                username="staff1@transitops.test", password="Password123", db=db
            )["access_token"]
            mgr_tok = auth_routes.login_for_access_token(
                username="mgr1@transitops.test", password="Password123", db=db
            )["access_token"]

            staff_user = get_current_user_optional(req(token=staff_tok), db)
            mgr_user = get_current_user_optional(req(token=mgr_tok), db)
            self.assertIsNotNone(staff_user)
            self.assertEqual(staff_user.role, "Staff")
            self.assertIsNotNone(mgr_user)
            self.assertEqual(mgr_user.role, "Manager")
            self.assertIsNotNone(admin_user)

            # 3. RBAC enforcement checks
            with self.assertRaises(HTTPException) as ctx:
                require_roles("Admin")(staff_user)
            self.assertEqual(ctx.exception.status_code, 403)

            with self.assertRaises(HTTPException) as ctx:
                require_roles("Admin", "Manager")(staff_user)
            self.assertEqual(ctx.exception.status_code, 403)

            resp_403 = web.users_list_page(request=req("/users", token=mgr_tok), db=db)
            self.assertEqual(resp_403.status_code, 403)

            # Unauthenticated web redirect to /login
            redir = web.dashboard_page(request=req("/dashboard"), db=db)
            self.assertEqual(redir.status_code, 303)
            self.assertEqual(redir.headers["location"], "/login")

            # 4. Vehicles creation
            v1 = vehicles_api.create_vehicle(
                VehicleCreate(
                    vehicle_number="KA-01-TR-101",
                    vehicle_type="Heavy Truck",
                    model="Tata Prima",
                    year=2024,
                    capacity=5000,
                    odometer=10000,
                    acquisition_cost=250000,
                ),
                db=db,
                _=mgr_user,
            )
            v2 = vehicles_api.create_vehicle(
                VehicleCreate(
                    vehicle_number="KA-01-VN-202",
                    vehicle_type="Cargo Van",
                    model="Sprinter",
                    year=2023,
                    capacity=1500,
                    odometer=5000,
                    acquisition_cost=120000,
                ),
                db=db,
                _=mgr_user,
            )

            # Duplicate vehicle rejected
            with self.assertRaises(HTTPException) as ctx:
                vehicles_api.create_vehicle(
                    VehicleCreate(vehicle_number="KA-01-TR-101", vehicle_type="Truck"),
                    db=db,
                    _=mgr_user,
                )
            self.assertEqual(ctx.exception.status_code, 400)

            # 5. Drivers creation (valid & expired)
            valid_exp = date.today() + timedelta(days=180)
            expired_exp = date.today() - timedelta(days=5)

            d_valid = drivers_api.create_driver(
                DriverCreate(
                    name="Ramesh Kumar",
                    phone="9999900001",
                    license_number="DL-VALID-001",
                    license_expiry=valid_exp,
                    safety_score=96,
                ),
                db=db,
                _=mgr_user,
            )
            d_expired = drivers_api.create_driver(
                DriverCreate(
                    name="Suresh Expired",
                    phone="9999900002",
                    license_number="DL-EXP-002",
                    license_expiry=expired_exp,
                    safety_score=78,
                ),
                db=db,
                _=mgr_user,
            )
            d_valid2 = drivers_api.create_driver(
                DriverCreate(
                    name="Vikram Rao",
                    phone="9999900003",
                    license_number="DL-VALID-003",
                    license_expiry=valid_exp,
                ),
                db=db,
                _=mgr_user,
            )

            # 6. Business Rule: Expired license driver cannot be assigned
            with self.assertRaises(HTTPException) as ctx:
                trips_api.create_trip(
                    TripCreate(
                        vehicle_id=v1.id,
                        driver_id=d_expired.id,
                        source="Bengaluru",
                        destination="Mysuru",
                        cargo_weight=1000,
                        distance=150,
                    ),
                    db=db,
                    _=staff_user,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("expired", ctx.exception.detail.lower())

            # 7. Business Rule: Prevent cargo from exceeding vehicle capacity
            with self.assertRaises(HTTPException) as ctx:
                trips_api.create_trip(
                    TripCreate(
                        vehicle_id=v2.id,
                        driver_id=d_valid.id,
                        source="Bengaluru",
                        destination="Chennai",
                        cargo_weight=2000,
                        distance=350,
                    ),
                    db=db,
                    _=staff_user,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("capacity", ctx.exception.detail.lower())

            # 8. Business Rule: Trip start auto-updates vehicle & driver status to On Trip
            trip1 = trips_api.create_trip(
                TripCreate(
                    vehicle_id=v1.id,
                    driver_id=d_valid.id,
                    source="Bengaluru",
                    destination="Hyderabad",
                    cargo_weight=4000,
                    distance=570,
                    toll_cost=1200,
                    revenue=35000,
                    status="Running",
                ),
                db=db,
                _=staff_user,
            )
            db.refresh(v1)
            db.refresh(d_valid)
            self.assertEqual(trip1.status, "Running")
            self.assertEqual(v1.status, "On Trip")
            self.assertEqual(d_valid.status, "On Trip")

            # 9. Business Rule: Prevent double-booking of vehicle & driver (both active & overlapping scheduled)
            with self.assertRaises(HTTPException) as ctx:
                trips_api.create_trip(
                    TripCreate(
                        vehicle_id=v1.id,
                        driver_id=d_valid2.id,
                        source="Pune",
                        destination="Mumbai",
                        cargo_weight=500,
                    ),
                    db=db,
                    _=staff_user,
                )
            self.assertEqual(ctx.exception.status_code, 400)

            with self.assertRaises(HTTPException) as ctx:
                trips_api.create_trip(
                    TripCreate(
                        vehicle_id=v2.id,
                        driver_id=d_valid.id,
                        source="Pune",
                        destination="Mumbai",
                        cargo_weight=500,
                    ),
                    db=db,
                    _=staff_user,
                )
            self.assertEqual(ctx.exception.status_code, 400)

            from datetime import datetime

            sched_trip = trips_api.create_trip(
                TripCreate(
                    vehicle_id=v2.id,
                    driver_id=d_valid2.id,
                    source="Hub A",
                    destination="Hub B",
                    cargo_weight=500,
                    scheduled_start=datetime(2027, 1, 10, 9, 0),
                    scheduled_end=datetime(2027, 1, 10, 15, 0),
                    status="Scheduled",
                ),
                db=db,
                _=staff_user,
            )
            self.assertEqual(sched_trip.status, "Scheduled")

            with self.assertRaises(HTTPException) as ctx:
                trips_api.create_trip(
                    TripCreate(
                        vehicle_id=v2.id,
                        driver_id=d_valid2.id,
                        source="Hub C",
                        destination="Hub D",
                        cargo_weight=300,
                        scheduled_start=datetime(2027, 1, 10, 12, 0),
                        scheduled_end=datetime(2027, 1, 10, 17, 0),
                        status="Scheduled",
                    ),
                    db=db,
                    _=staff_user,
                )
            self.assertEqual(ctx.exception.status_code, 400)

            # 10. Complete trip -> resets vehicle & driver to Available, updates odometer & expenses
            completed = trips_api.complete_trip(
                trip_id=trip1.id,
                body=TripCompleteRequest(
                    end_odometer=10600,
                    fuel_used=120,
                    fuel_cost=11400,
                    toll_cost=1500,
                    revenue=38000,
                ),
                db=db,
                _=staff_user,
            )
            db.refresh(v1)
            db.refresh(d_valid)
            self.assertEqual(completed.status, "Completed")
            self.assertEqual(completed.actual_distance, 600.0)
            self.assertEqual(v1.status, "Available")
            self.assertEqual(v1.odometer, 10600.0)
            self.assertEqual(d_valid.status, "Available")

            # 11. Business Rule: Vehicle under maintenance cannot be dispatched
            maint = maint_api.create_maintenance(
                MaintenanceCreate(
                    vehicle_id=v1.id,
                    service_type="Brake Service",
                    description="Replace brake pads",
                    cost=4500,
                    status="Pending",
                ),
                db=db,
                _=staff_user,
            )
            db.refresh(v1)
            self.assertEqual(v1.status, "Maintenance")

            with self.assertRaises(HTTPException) as ctx:
                trips_api.create_trip(
                    TripCreate(
                        vehicle_id=v1.id,
                        driver_id=d_valid.id,
                        source="Bengaluru",
                        destination="Kochi",
                        cargo_weight=1000,
                    ),
                    db=db,
                    _=staff_user,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("maintenance", ctx.exception.detail.lower())

            maint_api.complete_maintenance(maintenance_id=maint.id, db=db, _=staff_user)
            db.refresh(v1)
            self.assertEqual(v1.status, "Available")

            # 12. Fuel log + Manual Expense -> Centralized automatic operational expense calculation
            fuel_api.create_fuel(
                FuelCreate(
                    vehicle_id=v2.id,
                    quantity=50,
                    cost=4800,
                    odometer=5200,
                    station="Shell Highway",
                ),
                db=db,
                _=staff_user,
            )
            expenses_api.create_expense(
                ExpenseCreate(
                    vehicle_id=v2.id,
                    category="Repairs",
                    description="Windshield wiper replacement",
                    amount=600,
                ),
                db=db,
                _=staff_user,
            )

            summary = expenses_api.expenses_summary(db=db, _=staff_user)
            self.assertAlmostEqual(summary["fuel_expense"], 16200.0)
            self.assertAlmostEqual(summary["maintenance_expense"], 5100.0)
            self.assertAlmostEqual(summary["toll_expense"], 1500.0)
            self.assertAlmostEqual(summary["total_expense"], 22800.0)

            # 13. Dashboard & Reports analytics
            dash = dash_api.dashboard(db=db, _=staff_user)
            self.assertEqual(dash["summary"]["total_vehicles"], 2)
            self.assertEqual(dash["summary"]["completed_trips"], 1)

            rep = reports_api.reports(db=db, _=staff_user)
            self.assertEqual(rep["total_distance"], 600.0)
            self.assertEqual(rep["total_revenue"], 38000.0)
            self.assertAlmostEqual(rep["net_profit"], 15200.0)

            # 14. Admin User Management API & Health / API Signup (used by GitHub Pages SPA)
            health = self.app.router.routes[0]
            from backend.main import health_check

            self.assertEqual(health_check()["status"], "ok")
            spa_user = auth_routes.api_signup(
                UserCreate(
                    email="spa@transitops.test",
                    password="Password123",
                    role="Staff",
                    full_name="SPA User",
                ),
                db=db,
            )
            self.assertEqual(spa_user.email, "spa@transitops.test")

            all_users = users_api.list_users(db=db, _=admin_user)
            self.assertGreaterEqual(len(all_users), 3)

            # 14b. Web form POST handlers end-to-end
            r_veh = web.add_vehicle_submit(
                request=req("/vehicles/add", "POST", token=mgr_tok),
                vehicle_number="KA-09-WEB-77",
                vehicle_type="Van",
                model="Eeco",
                year="2024",
                capacity="900",
                odometer="100",
                acquisition_cost="60000",
                status="Available",
                db=db,
            )
            self.assertEqual(r_veh.status_code, 303)
            web_veh = db.query(Vehicle).filter(Vehicle.vehicle_number == "KA-09-WEB-77").first()
            self.assertIsNotNone(web_veh)

            r_drv = web.add_driver_submit(
                request=req("/drivers/add", "POST", token=mgr_tok),
                name="Arjun Web",
                phone="8888877777",
                license_number="DL-WEB-99",
                license_category="Commercial",
                license_expiry=(date.today() + timedelta(days=90)).isoformat(),
                safety_score="95",
                incident_count="0",
                safety_notes="Clean record",
                status="Available",
                db=db,
            )
            self.assertEqual(r_drv.status_code, 303)
            web_drv = db.query(Driver).filter(Driver.license_number == "DL-WEB-99").first()
            self.assertIsNotNone(web_drv)

            # Overweight cargo via web form returns 400 with error message rendered
            r_over = web.create_trip_submit(
                request=req("/trips/create", "POST", token=staff_tok),
                vehicle_id=web_veh.id,
                driver_id=web_drv.id,
                source="City A",
                destination="City B",
                cargo_weight="1500",
                distance="100",
                status="Running",
                scheduled_start=None,
                scheduled_end=None,
                toll_cost="0",
                revenue="5000",
                notes=None,
                db=db,
            )
            self.assertEqual(r_over.status_code, 400)
            self.assertIn("exceeds vehicle", r_over.body.decode("utf-8"))

            r_trip = web.create_trip_submit(
                request=req("/trips/create", "POST", token=staff_tok),
                vehicle_id=web_veh.id,
                driver_id=web_drv.id,
                source="City A",
                destination="City B",
                cargo_weight="500",
                distance="120",
                status="Scheduled",
                scheduled_start=None,
                scheduled_end=None,
                toll_cost="200",
                revenue="8000",
                notes="Web scheduled trip",
                db=db,
            )
            self.assertEqual(r_trip.status_code, 303)
            web_trip_id = int(r_trip.headers["location"].split("/")[-1])

            r_disp = web.dispatch_trip_submit(
                trip_id=web_trip_id, request=req(f"/trips/{web_trip_id}/dispatch", "POST", token=staff_tok), db=db
            )
            self.assertEqual(r_disp.status_code, 303)

            r_comp = web.complete_trip_submit(
                trip_id=web_trip_id,
                request=req(f"/trips/{web_trip_id}/complete", "POST", token=staff_tok),
                end_odometer="230",
                fuel_used="15",
                fuel_cost="1400",
                toll_cost="250",
                revenue="8500",
                db=db,
            )
            self.assertEqual(r_comp.status_code, 303)

            r_fuel = web.add_fuel_submit(
                request=req("/fuel/add", "POST", token=staff_tok),
                vehicle_id=web_veh.id,
                trip_id="",
                quantity=20.0,
                cost=1900.0,
                odometer="250",
                station="HPCL",
                date_val=date.today().isoformat(),
                db=db,
            )
            self.assertEqual(r_fuel.status_code, 303, r_fuel.body.decode("utf-8"))

            r_exp = web.add_expense_submit(
                request=req("/expenses/add", "POST", token=staff_tok),
                category="Tolls",
                vehicle_id=str(web_veh.id),
                description="Expressway toll",
                amount=350.0,
                date_val=date.today().isoformat(),
                db=db,
            )
            self.assertEqual(r_exp.status_code, 303)

            r_maint = web.create_maintenance_submit(
                request=req("/maintenance/create", "POST", token=staff_tok),
                vehicle_id=web_veh.id,
                service_type="Inspection",
                description="Quarterly check",
                service_date=date.today().isoformat(),
                next_service_date=(date.today() + timedelta(days=15)).isoformat(),
                cost="1000",
                status="Pending",
                db=db,
            )
            self.assertEqual(r_maint.status_code, 303)
            web_maint = db.query(Maintenance).filter(Maintenance.vehicle_id == web_veh.id).first()
            self.assertIsNotNone(web_maint)
            r_mcomp = web.complete_maintenance_submit(
                maintenance_id=web_maint.id,
                request=req(f"/maintenance/{web_maint.id}/complete", "POST", token=staff_tok),
                db=db,
            )
            self.assertEqual(r_mcomp.status_code, 303)

            # 15. Render every single HTML page with real data and verify 200 OK
            pages = [
                web.login_page(request=req("/login"), db=db),
                web.signup_page(request=req("/signup")),
                web.forgot_password_page(request=req("/forgot-password"), db=db),
                web.reset_password_page(request=req("/reset-password"), db=db),
                web.dashboard_page(request=req("/dashboard", token=admin_tok), db=db),
                web.vehicles_list_page(request=req("/vehicles", token=admin_tok), db=db),
                web.add_vehicle_page(request=req("/vehicles/add", token=admin_tok), db=db),
                web.edit_vehicle_page(vehicle_id=v1.id, request=req(f"/vehicles/{v1.id}/edit", token=admin_tok), db=db),
                web.drivers_list_page(request=req("/drivers", token=admin_tok), db=db),
                web.add_driver_page(request=req("/drivers/add", token=admin_tok), db=db),
                web.edit_driver_page(driver_id=d_valid.id, request=req(f"/drivers/{d_valid.id}/edit", token=admin_tok), db=db),
                web.trips_list_page(request=req("/trips", token=admin_tok), db=db),
                web.create_trip_page(request=req("/trips/create", token=admin_tok), db=db),
                web.trip_details_page(trip_id=trip1.id, request=req(f"/trips/{trip1.id}", token=admin_tok), db=db),
                web.maintenance_list_page(request=req("/maintenance", token=admin_tok), db=db),
                web.create_maintenance_page(request=req("/maintenance/create", token=admin_tok), db=db),
                web.fuel_list_page(request=req("/fuel", token=admin_tok), db=db),
                web.add_fuel_page(request=req("/fuel/add", token=admin_tok), db=db),
                web.expenses_list_page(request=req("/expenses", token=admin_tok), db=db),
                web.add_expense_page(request=req("/expenses/add", token=admin_tok), db=db),
                web.reports_page(request=req("/reports", token=admin_tok), db=db),
                web.users_list_page(request=req("/users", token=admin_tok), db=db),
                web.profile_page(request=req("/profile", token=admin_tok), db=db),
            ]
            for resp in pages:
                self.assertEqual(resp.status_code, 200)
                self.assertGreater(len(resp.body), 100)
        finally:
            db.close()

    def test_otp_delivery_through_resend(self):
        import json
        from unittest.mock import patch

        from backend.services.email_service import EmailDeliveryError, send_otp_email

        email_env = {
            "OTP_EMAIL_PROVIDER": "resend",
            "RESEND_API_KEY": "test-only-key",
            "RESEND_FROM_EMAIL": "TransitOps <noreply@example.test>",
        }
        with patch.dict(os.environ, email_env), patch("backend.services.email_service.HTTPSConnection") as https:
            connection = https.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 200
            send_otp_email("operator@example.test", "102030")
            https.assert_called_once_with("api.resend.com", timeout=15)
            args, kwargs = connection.request.call_args
            self.assertEqual(args, ("POST", "/emails"))
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-only-key")
            payload = json.loads(kwargs["body"])
            self.assertEqual(payload["from"], email_env["RESEND_FROM_EMAIL"])
            self.assertEqual(payload["to"], ["operator@example.test"])
            self.assertIn("102030", payload["text"])
            connection.close.assert_called_once()

            response.status = 403
            response.read.return_value = b'{"message": "Domain not verified"}'
            with self.assertRaisesRegex(EmailDeliveryError, r"HTTP 403\): Domain not verified"):
                send_otp_email("operator@example.test", "102030")

    def test_forgot_password_otp_and_smtp_flow(self):
        import re
        from datetime import datetime, timezone
        from unittest.mock import MagicMock, patch

        from backend.model import PasswordResetOTP, User
        from backend.routes import auth_routes, web
        from backend.schemas import ForgotPasswordRequest, ResetPasswordRequest, UserCreate, VerifyOTPRequest

        def req(path="/", method="GET"):
            r = make_request(path, method)
            r.scope["router"] = self.app.router
            return r

        db = self.SessionLocal()
        try:
            reset_email = "resetuser@transitops.test"
            if not db.query(User).filter(User.email == reset_email).first():
                auth_routes.api_signup(
                    UserCreate(email=reset_email, password="OldPassword123", role="Staff"),
                    db=db,
                )

            # Login page exposes Forgot password link
            login_html = web.login_page(request=req("/login"), db=db).body.decode("utf-8")
            self.assertIn("/forgot-password", login_html)

            # 1. Missing SMTP credentials produce a private log and no dangling OTP.
            with patch.dict(
                os.environ,
                {"OTP_EMAIL_PROVIDER": "smtp", "SMTP_USERNAME": "", "SMTP_PASSWORD": "", "SMTP_FROM_EMAIL": ""},
                clear=False,
            ), self.assertLogs("backend.services.password_reset_service", level="WARNING") as logs:
                missing_config_response = auth_routes.api_forgot_password(ForgotPasswordRequest(email=reset_email), db=db)
                self.assertIn("SMTP_USERNAME", logs.output[0])
            self.assertEqual(
                db.query(PasswordResetOTP).filter(PasswordResetOTP.email == reset_email).count(),
                0,
            )

            # 2. Successful OTP generation + SMTP delivery (mocked smtplib.SMTP)
            sent_messages = []

            def fake_smtp_factory(*args, **kwargs):
                server = MagicMock()
                server.__enter__.return_value = server
                server.send_message.side_effect = lambda m: sent_messages.append(m)
                return server

            smtp_env = {
                "OTP_EMAIL_PROVIDER": "smtp",
                "SMTP_HOST": "smtp.gmail.com",
                "SMTP_PORT": "587",
                "SMTP_USE_TLS": "true",
                "SMTP_USE_SSL": "false",
                "SMTP_USERNAME": "noreply@transitops.test",
                "SMTP_PASSWORD": "app-password-1234",
                "SMTP_FROM_EMAIL": "noreply@transitops.test",
                "OTP_RESEND_COOLDOWN_SECONDS": "60",
                "OTP_MAX_ATTEMPTS": "3",
            }

            with patch.dict(os.environ, smtp_env, clear=False), patch(
                "backend.services.email_service.smtplib.SMTP", side_effect=fake_smtp_factory
            ) as smtp_cls:
                res = auth_routes.api_forgot_password(ForgotPasswordRequest(email=reset_email), db=db)
                self.assertIn("OTP", res["message"])
                smtp_cls.assert_called_once_with("smtp.gmail.com", 587, timeout=15)

            self.assertEqual(len(sent_messages), 1)
            body_text = sent_messages[0].get_body(preferencelist=("plain",)).get_content()
            match = re.search(r"\b(\d{6})\b", body_text)
            self.assertIsNotNone(match, f"Expected 6-digit OTP in email body: {body_text}")
            otp_code = match.group(1)

            otp_record = (
                db.query(PasswordResetOTP)
                .filter(PasswordResetOTP.email == reset_email, PasswordResetOTP.is_used == 0)
                .first()
            )
            self.assertIsNotNone(otp_record)
            self.assertNotEqual(otp_record.otp_hash, otp_code)

            # 3. Resend cooldown prevents immediate re-request
            with patch.dict(os.environ, smtp_env, clear=False), patch(
                "backend.services.email_service.smtplib.SMTP", side_effect=fake_smtp_factory
            ) as smtp_cls:
                cooldown_response = auth_routes.api_forgot_password(ForgotPasswordRequest(email=reset_email), db=db)
                smtp_cls.assert_not_called()

            # 4. Unknown email does not send SMTP mail and returns generic message
            with patch.dict(os.environ, smtp_env, clear=False), patch(
                "backend.services.email_service.smtplib.SMTP", side_effect=fake_smtp_factory
            ):
                unknown_res = auth_routes.api_forgot_password(
                    ForgotPasswordRequest(email="nobody@transitops.test"), db=db
                )
                self.assertEqual(unknown_res, missing_config_response)
                self.assertEqual(unknown_res, cooldown_response)
            self.assertEqual(len(sent_messages), 1)

            # 5. Wrong OTP increments attempts and locks after max_attempts
            wrong_otp = "000000" if otp_code != "000000" else "999999"
            with patch.dict(os.environ, smtp_env, clear=False):
                for _ in range(3):
                    with self.assertRaises(HTTPException) as ctx:
                        auth_routes.api_verify_otp(VerifyOTPRequest(email=reset_email, otp=wrong_otp), db=db)
                    self.assertEqual(ctx.exception.status_code, 400)

                # Even the real OTP is now invalidated after exceeding max attempts
                with self.assertRaises(HTTPException) as ctx:
                    auth_routes.api_verify_otp(VerifyOTPRequest(email=reset_email, otp=otp_code), db=db)
                self.assertEqual(ctx.exception.status_code, 400)

            # 6. Request a fresh OTP (cooldown=0) and verify + reset via API
            smtp_env_no_cooldown = dict(smtp_env, OTP_RESEND_COOLDOWN_SECONDS="0")
            with patch.dict(os.environ, smtp_env_no_cooldown, clear=False), patch(
                "backend.services.email_service.smtplib.SMTP", side_effect=fake_smtp_factory
            ):
                auth_routes.api_forgot_password(ForgotPasswordRequest(email=reset_email), db=db)

            self.assertEqual(len(sent_messages), 2)
            otp_code_2 = re.search(
                r"\b(\d{6})\b",
                sent_messages[1].get_body(preferencelist=("plain",)).get_content(),
            ).group(1)

            verify_res = auth_routes.api_verify_otp(
                VerifyOTPRequest(email=reset_email, otp=otp_code_2), db=db
            )
            self.assertTrue(verify_res["valid"])

            reset_res = auth_routes.api_reset_password(
                ResetPasswordRequest(
                    email=reset_email,
                    otp=otp_code_2,
                    new_password="NewPassword456",
                    confirm_password="NewPassword456",
                ),
                db=db,
            )
            self.assertIn("reset successfully", reset_res["message"].lower())

            # Old password fails; new password succeeds; OTP cannot be reused
            with self.assertRaises(HTTPException):
                auth_routes.login_for_access_token(
                    username=reset_email, password="OldPassword123", db=db
                )
            tok = auth_routes.login_for_access_token(
                username=reset_email, password="NewPassword456", db=db
            )
            self.assertIn("access_token", tok)

            with self.assertRaises(HTTPException) as ctx:
                auth_routes.api_reset_password(
                    ResetPasswordRequest(
                        email=reset_email,
                        otp=otp_code_2,
                        new_password="AnotherPassword789",
                        confirm_password="AnotherPassword789",
                    ),
                    db=db,
                )
            self.assertEqual(ctx.exception.status_code, 400)

            # 7. Web HTML form flow + expired OTP check
            with patch.dict(os.environ, smtp_env_no_cooldown, clear=False), patch(
                "backend.services.email_service.smtplib.SMTP", side_effect=fake_smtp_factory
            ):
                web_forgot_resp = auth_routes.forgot_password_submit(
                    request=req("/auth/forgot-password", "POST"),
                    email=reset_email,
                    db=db,
                )
                self.assertEqual(web_forgot_resp.status_code, 303)
                self.assertIn("/reset-password", web_forgot_resp.headers["location"])

            otp_code_3 = re.search(
                r"\b(\d{6})\b",
                sent_messages[2].get_body(preferencelist=("plain",)).get_content(),
            ).group(1)

            # Mismatched confirm password returns 400 HTML
            bad_web_reset = auth_routes.reset_password_submit(
                request=req("/auth/reset-password", "POST"),
                email=reset_email,
                otp=otp_code_3,
                new_password="WebPassword999",
                confirm_password="Mismatch999",
                db=db,
            )
            self.assertEqual(bad_web_reset.status_code, 400)
            self.assertIn("do not match", bad_web_reset.body.decode("utf-8"))

            # Valid web reset redirects to /login?reset=1
            ok_web_reset = auth_routes.reset_password_submit(
                request=req("/auth/reset-password", "POST"),
                email=reset_email,
                otp=otp_code_3,
                new_password="WebPassword999",
                confirm_password="WebPassword999",
                db=db,
            )
            self.assertEqual(ok_web_reset.status_code, 303)
            self.assertEqual(ok_web_reset.headers["location"], "/login?reset=1")

            login_after_reset = web.login_page(request=req("/login"), reset="1", db=db)
            self.assertEqual(login_after_reset.status_code, 200)
            self.assertIn("Password reset successfully", login_after_reset.body.decode("utf-8"))

            # Verify expired OTP is rejected
            with patch.dict(os.environ, smtp_env_no_cooldown, clear=False), patch(
                "backend.services.email_service.smtplib.SMTP", side_effect=fake_smtp_factory
            ):
                auth_routes.api_forgot_password(ForgotPasswordRequest(email=reset_email), db=db)
            otp_code_4 = re.search(
                r"\b(\d{6})\b",
                sent_messages[3].get_body(preferencelist=("plain",)).get_content(),
            ).group(1)
            latest_otp = (
                db.query(PasswordResetOTP)
                .filter(PasswordResetOTP.email == reset_email, PasswordResetOTP.is_used == 0)
                .order_by(PasswordResetOTP.id.desc())
                .first()
            )
            latest_otp.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()

            with self.assertRaises(HTTPException) as ctx:
                auth_routes.api_verify_otp(VerifyOTPRequest(email=reset_email, otp=otp_code_4), db=db)
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("expired", ctx.exception.detail.lower())

            # Verify Gmail app password spaces are stripped automatically
            from backend.config import get_smtp_settings

            with patch.dict(
                os.environ,
                {
                    "SMTP_HOST": "smtp.gmail.com",
                    "SMTP_USERNAME": "sender@gmail.com",
                    "SMTP_PASSWORD": "abcd efgh ijkl mnop",
                },
                clear=False,
            ):
                self.assertEqual(get_smtp_settings()["password"], "abcdefghijklmnop")
        finally:
            db.close()

    def test_security_profile_database_and_fk_improvements(self):
        from sqlalchemy import create_engine, event, text
        from sqlalchemy.orm import sessionmaker

        from backend.database import Base, ensure_schema_columns, normalize_database_url
        from backend.main import health_details
        from backend.model import Driver, Expense, Fuel, Maintenance, Trip, User, Vehicle
        from backend.rate_limit import SlidingWindowRateLimiter
        from backend.routes import (
            auth_routes,
            drivers as drivers_api,
            expenses as expenses_api,
            fuel as fuel_api,
            maintenance as maint_api,
            trips as trips_api,
            users as users_api,
            vehicles as vehicles_api,
        )
        from backend.schemas import (
            ChangePasswordRequest,
            DriverCreate,
            ExpenseCreate,
            ExpenseUpdate,
            FuelCreate,
            MaintenanceCreate,
            MaintenanceUpdate,
            TripCompleteRequest,
            TripCreate,
            UserCreate,
            UserProfileUpdate,
            UserUpdate,
            VehicleCreate,
        )

        # 1. Database URL normalization & inspector-based schema migration
        self.assertEqual(
            normalize_database_url("postgres://user:pass@host:5432/transitops"),
            "postgresql://user:pass@host:5432/transitops",
        )
        mig_tmp = tempfile.mkdtemp(prefix="transitops_mig_")
        try:
            mig_eng = create_engine(
                f"sqlite:///{(Path(mig_tmp) / 'legacy.db').as_posix()}",
                connect_args={"check_same_thread": False},
            )
            with mig_eng.begin() as conn:
                conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR, password VARCHAR, role VARCHAR)"))
            ensure_schema_columns(mig_eng)
            with mig_eng.connect() as conn:
                cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
            self.assertIn("full_name", cols)
            self.assertIn("is_active", cols)
            mig_eng.dispose()
        finally:
            shutil.rmtree(mig_tmp, ignore_errors=True)

        # 2. Rate limiter check
        limiter = SlidingWindowRateLimiter()
        limiter.check("login:1.2.3.4", max_requests=2, window_seconds=60)
        limiter.check("login:1.2.3.4", max_requests=2, window_seconds=60)
        with self.assertRaises(HTTPException) as ctx:
            limiter.check("login:1.2.3.4", max_requests=2, window_seconds=60)
        self.assertEqual(ctx.exception.status_code, 429)

        # 3. Health details does not expose secrets
        details = health_details()
        self.assertEqual(details["status"], "ok")
        self.assertEqual(details["database"], "ok")
        self.assertIn("email_configured", details)

        # 4. Isolated DB tests with PRAGMA foreign_keys=ON for RBAC, profile, and FK-safe deletes
        sec_tmp = tempfile.mkdtemp(prefix="transitops_sec_")
        try:
            sec_eng = create_engine(
                f"sqlite:///{(Path(sec_tmp) / 'sec.db').as_posix()}",
                connect_args={"check_same_thread": False},
            )

            @event.listens_for(sec_eng, "connect")
            def _fk_on(dbapi_conn, _rec):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()

            Base.metadata.create_all(bind=sec_eng)
            SecSession = sessionmaker(autocommit=False, autoflush=False, bind=sec_eng)
            db = SecSession()
            try:
                # First user becomes Admin regardless of requested role
                u1 = auth_routes.api_signup(
                    UserCreate(email="soleadmin@transitops.test", password="Password123", role="Staff"),
                    db=db,
                )
                self.assertEqual(u1.role, "Admin")

                # Second user requesting Admin is forced to Staff
                u2 = auth_routes.api_signup(
                    UserCreate(email="escalate@transitops.test", password="Password123", role="Admin"),
                    db=db,
                )
                self.assertEqual(u2.role, "Staff")

                # Sole active Admin cannot be demoted
                with self.assertRaises(HTTPException) as ctx:
                    users_api.update_user(u1.id, UserUpdate(role="Staff"), db=db, current_user=u1)
                self.assertEqual(ctx.exception.status_code, 400)

                # >72 byte password rejected cleanly
                with self.assertRaises(HTTPException) as ctx:
                    users_api.create_user(
                        UserCreate(email="longpwd@transitops.test", password="A" * 80, role="Staff"),
                        db=db,
                        _=u1,
                    )
                self.assertEqual(ctx.exception.status_code, 400)

                # Self-service profile update & change password
                updated_me = auth_routes.update_current_user(
                    UserProfileUpdate(full_name="Chief Admin"), db=db, current_user=u1
                )
                self.assertEqual(updated_me.full_name, "Chief Admin")

                with self.assertRaises(HTTPException) as ctx:
                    auth_routes.change_password(
                        ChangePasswordRequest(
                            current_password="WrongPassword",
                            new_password="NewPassword123",
                            confirm_password="NewPassword123",
                        ),
                        db=db,
                        current_user=u1,
                    )
                self.assertEqual(ctx.exception.status_code, 400)

                pwd_res = auth_routes.change_password(
                    ChangePasswordRequest(
                        current_password="Password123",
                        new_password="NewPassword123",
                        confirm_password="NewPassword123",
                    ),
                    db=db,
                    current_user=u1,
                )
                self.assertIn("updated", pwd_res["message"].lower())

                # Fuel trip validation + synced expense edit guard + FK-safe vehicle/trip delete
                veh = vehicles_api.create_vehicle(
                    VehicleCreate(vehicle_number="KA-88-SEC-1", vehicle_type="Truck", capacity=3000),
                    db=db,
                    _=u1,
                )
                with self.assertRaises(HTTPException) as ctx:
                    fuel_api.create_fuel(
                        FuelCreate(vehicle_id=veh.id, trip_id=99999, quantity=10, cost=900),
                        db=db,
                        _=u1,
                    )
                self.assertEqual(ctx.exception.status_code, 404)

                fuel_rec = fuel_api.create_fuel(
                    FuelCreate(vehicle_id=veh.id, quantity=20, cost=1800),
                    db=db,
                    _=u1,
                )
                synced_exp = db.query(Expense).filter(
                    Expense.source_type == "fuel", Expense.source_id == fuel_rec.id
                ).first()
                self.assertIsNotNone(synced_exp)

                with self.assertRaises(HTTPException) as ctx:
                    expenses_api.update_expense(
                        synced_exp.id, ExpenseUpdate(amount=999), db=db, _=u1
                    )
                self.assertEqual(ctx.exception.status_code, 400)

                # Deleting vehicle detaches trip/vehicle expenses cleanly under PRAGMA foreign_keys=ON
                drv = drivers_api.create_driver(
                    DriverCreate(
                        name="FK Test Driver",
                        license_number="DL-FK-001",
                        license_expiry=date.today() + timedelta(days=60),
                    ),
                    db=db,
                    _=u1,
                )
                trip_fk = trips_api.create_trip(
                    TripCreate(
                        vehicle_id=veh.id,
                        driver_id=drv.id,
                        source="Origin",
                        destination="Dest",
                        cargo_weight=100,
                        toll_cost=150,
                        status="Running",
                    ),
                    db=db,
                    _=u1,
                )
                maint_fk = maint_api.create_maintenance(
                    MaintenanceCreate(vehicle_id=veh.id, cost=200, status="Completed"),
                    db=db,
                    _=u1,
                )
                # Cannot reopen maintenance while vehicle is On Trip
                with self.assertRaises(HTTPException) as ctx:
                    maint_api.update_maintenance(
                        maint_fk.id, MaintenanceUpdate(status="Pending"), db=db, _=u1
                    )
                self.assertEqual(ctx.exception.status_code, 400)

                trips_api.complete_trip(
                    trip_fk.id,
                    body=TripCompleteRequest(end_odometer=120, fuel_used=15, fuel_cost=1200),
                    db=db,
                    _=u1,
                )

                vehicles_api.delete_vehicle(veh.id, db=db, _=u1)
                db.refresh(synced_exp)
                self.assertIsNone(synced_exp.vehicle_id)

                # Deleting driver with completed trips & linked fuel/expenses succeeds cleanly under FK
                veh2 = vehicles_api.create_vehicle(
                    VehicleCreate(vehicle_number="KA-88-SEC-2", vehicle_type="Van", capacity=1000),
                    db=db,
                    _=u1,
                )
                trip_fk2 = trips_api.create_trip(
                    TripCreate(
                        vehicle_id=veh2.id,
                        driver_id=drv.id,
                        source="A",
                        destination="B",
                        cargo_weight=50,
                        toll_cost=90,
                        status="Running",
                    ),
                    db=db,
                    _=u1,
                )
                trips_api.complete_trip(
                    trip_fk2.id,
                    body=TripCompleteRequest(end_odometer=50, fuel_used=5, fuel_cost=450),
                    db=db,
                    _=u1,
                )
                drivers_api.delete_driver(drv.id, db=db, _=u1)
                self.assertIsNone(db.query(Driver).filter(Driver.id == drv.id).first())
            finally:
                db.close()
                sec_eng.dispose()
        finally:
            shutil.rmtree(sec_tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
