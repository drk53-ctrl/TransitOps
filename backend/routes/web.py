from datetime import date, datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from backend.auth import VALID_ROLES, get_current_user_optional, hash_password, validate_password_strength
from backend.database import get_db
from backend.model import Driver, Expense, Fuel, Maintenance, Trip, User, Vehicle
from backend.routes.drivers import _driver_has_active_trip, delete_driver_record
from backend.routes.trips import delete_trip_record
from backend.routes.users import would_remove_last_active_admin
from backend.routes.vehicles import _has_active_trip, delete_vehicle_record
from backend.schemas import FuelCreate, MaintenanceCreate, TripCreate
from backend.services.analytics_service import get_dashboard_data, get_reports_analytics
from backend.services.expense_service import (
    get_expense_breakdown,
)
from backend.services.fuel_service import create_fuel_service, delete_fuel_service
from backend.services.maintenance_service import (
    complete_maintenance_service,
    create_maintenance_service,
    delete_maintenance_service,
    get_maintenance_alerts,
)
from backend.services.trip_service import (
    cancel_trip_service,
    complete_trip_service,
    create_trip_service,
    dispatch_trip_service,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "frontend" / "templates"))

router = APIRouter(tags=["Web"])


def _parse_date(val: Optional[str]) -> Optional[date]:
    if not val or not val.strip():
        return None
    return date.fromisoformat(val.strip())


def _parse_datetime(val: Optional[str]) -> Optional[datetime]:
    if not val or not val.strip():
        return None
    return datetime.fromisoformat(val.strip())


def _parse_float(val: Optional[str], default: Optional[float] = None) -> Optional[float]:
    if val is None or not str(val).strip():
        return default
    return float(val)


def _parse_int(val: Optional[str], default: Optional[int] = None) -> Optional[int]:
    if val is None or not str(val).strip():
        return default
    return int(val)


def _require_web_user(request: Request, db: Session):
    user = get_current_user_optional(request, db)
    if not user:
        return None, RedirectResponse(url="/login", status_code=303)
    return user, None


def _is_manager_or_admin(user: User) -> bool:
    return (user.role or "").lower() in ("admin", "manager")


def _is_admin(user: User) -> bool:
    return (user.role or "").lower() == "admin"


def _forbidden(request: Request, user: User, message: str = "You do not have permission to perform this action."):
    return templates.TemplateResponse(
        request=request,
        name="403.html",
        context={"user": user, "message": message},
        status_code=403,
    )


# ---------------- AUTH ----------------


@router.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    if user:
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(request=request, name="login.html", context={})


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    registered: Optional[str] = None,
    reset: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if user:
        return RedirectResponse(url="/dashboard", status_code=303)
    success = None
    if reset:
        success = "Password reset successfully. Please log in with your new password."
    elif registered:
        success = "Account created successfully. Please log in."
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"success": success},
    )


@router.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    return templates.TemplateResponse(request=request, name="signup.html", context={})


@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    if user:
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="forgot_password.html",
        context={},
    )


@router.get("/reset-password", response_class=HTMLResponse)
def reset_password_page(
    request: Request,
    email: Optional[str] = None,
    sent: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if user:
        return RedirectResponse(url="/dashboard", status_code=303)
    success = (
        "If an active account with that email exists, a 6-digit OTP has been sent."
        if sent
        else None
    )
    return templates.TemplateResponse(
        request=request,
        name="reset_password.html",
        context={"email": email or "", "success": success},
    )


@router.get("/logout")
def logout_web():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("access_token")
    return response


# ---------------- DASHBOARD ----------------


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    data = get_dashboard_data(db)
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "user": user,
            "summary": data["summary"],
            "recent_trips": data["recent_trips"],
            "active_trip_list": data["active_trip_list"],
            "upcoming_maintenance": data["upcoming_maintenance"],
            "expired_license_drivers": data["expired_license_drivers"],
            "expiring_license_drivers": data["expiring_license_drivers"],
            "expense_breakdown": data["expense_breakdown"],
        },
    )


# ---------------- VEHICLES ----------------


@router.get("/vehicles", response_class=HTMLResponse)
def vehicles_list_page(
    request: Request,
    status: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    query = db.query(Vehicle)
    if status and status != "All":
        query = query.filter(Vehicle.status == status)
    vehicles = query.order_by(Vehicle.id.desc()).all()

    return templates.TemplateResponse(
        request=request,
        name="vehicles/list.html",
        context={
            "user": user,
            "vehicles": vehicles,
            "selected_status": status or "All",
            "error": error,
        },
    )


@router.get("/vehicles/add", response_class=HTMLResponse)
def add_vehicle_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can add vehicles.")

    return templates.TemplateResponse(
        request=request,
        name="vehicles/add.html",
        context={"user": user},
    )


@router.post("/vehicles/add", response_class=HTMLResponse)
def add_vehicle_submit(
    request: Request,
    vehicle_number: str = Form(...),
    vehicle_type: str = Form(...),
    model: Optional[str] = Form(None),
    year: Optional[str] = Form(None),
    capacity: Optional[str] = Form(None),
    odometer: Optional[str] = Form("0"),
    acquisition_cost: Optional[str] = Form("0"),
    status: str = Form("Available"),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can add vehicles.")

    clean_num = vehicle_number.strip()
    if db.query(Vehicle).filter(Vehicle.vehicle_number == clean_num).first():
        return templates.TemplateResponse(
            request=request,
            name="vehicles/add.html",
            context={"user": user, "error": f"Vehicle number '{clean_num}' already exists."},
            status_code=400,
        )

    vehicle = Vehicle(
        vehicle_number=clean_num,
        vehicle_type=vehicle_type.strip(),
        model=model.strip() if model else None,
        year=_parse_int(year),
        capacity=_parse_float(capacity),
        odometer=_parse_float(odometer, 0.0),
        acquisition_cost=_parse_float(acquisition_cost, 0.0),
        status=status,
    )
    db.add(vehicle)
    db.commit()
    return RedirectResponse(url="/vehicles", status_code=303)


@router.get("/vehicles/{vehicle_id}/edit", response_class=HTMLResponse)
def edit_vehicle_page(vehicle_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can edit vehicles.")

    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        return templates.TemplateResponse(
            request=request, name="404.html", context={"user": user}, status_code=404
        )
    return templates.TemplateResponse(
        request=request,
        name="vehicles/edit.html",
        context={"user": user, "vehicle": vehicle},
    )


@router.post("/vehicles/{vehicle_id}/edit", response_class=HTMLResponse)
def edit_vehicle_submit(
    vehicle_id: int,
    request: Request,
    vehicle_number: str = Form(...),
    vehicle_type: str = Form(...),
    model: Optional[str] = Form(None),
    year: Optional[str] = Form(None),
    capacity: Optional[str] = Form(None),
    odometer: Optional[str] = Form("0"),
    acquisition_cost: Optional[str] = Form("0"),
    status: str = Form("Available"),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can edit vehicles.")

    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        return templates.TemplateResponse(
            request=request, name="404.html", context={"user": user}, status_code=404
        )

    clean_num = vehicle_number.strip()
    dup = (
        db.query(Vehicle)
        .filter(Vehicle.vehicle_number == clean_num, Vehicle.id != vehicle_id)
        .first()
    )
    if dup:
        return templates.TemplateResponse(
            request=request,
            name="vehicles/edit.html",
            context={
                "user": user,
                "vehicle": vehicle,
                "error": f"Vehicle number '{clean_num}' already exists.",
            },
            status_code=400,
        )

    if status != "On Trip" and _has_active_trip(db, vehicle_id):
        return templates.TemplateResponse(
            request=request,
            name="vehicles/edit.html",
            context={
                "user": user,
                "vehicle": vehicle,
                "error": "Cannot change vehicle status while it has an active trip.",
            },
            status_code=400,
        )

    vehicle.vehicle_number = clean_num
    vehicle.vehicle_type = vehicle_type.strip()
    vehicle.model = model.strip() if model else None
    vehicle.year = _parse_int(year)
    vehicle.capacity = _parse_float(capacity)
    vehicle.odometer = _parse_float(odometer, vehicle.odometer or 0.0)
    vehicle.acquisition_cost = _parse_float(acquisition_cost, vehicle.acquisition_cost or 0.0)
    vehicle.status = status
    db.commit()
    return RedirectResponse(url="/vehicles", status_code=303)


@router.post("/vehicles/{vehicle_id}/delete")
def delete_vehicle_submit(vehicle_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can delete vehicles.")

    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if vehicle:
        if vehicle.status == "On Trip":
            return RedirectResponse(
                url="/vehicles?error=Cannot+delete+a+vehicle+currently+On+Trip",
                status_code=303,
            )
        delete_vehicle_record(db, vehicle)
    return RedirectResponse(url="/vehicles", status_code=303)


# ---------------- DRIVERS ----------------


@router.get("/drivers", response_class=HTMLResponse)
def drivers_list_page(
    request: Request,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    drivers = db.query(Driver).order_by(Driver.id.desc()).all()
    today = date.today()
    return templates.TemplateResponse(
        request=request,
        name="drivers/list.html",
        context={
            "user": user,
            "drivers": drivers,
            "today": today,
            "error": error,
        },
    )


@router.get("/drivers/add", response_class=HTMLResponse)
def add_driver_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can add drivers.")

    return templates.TemplateResponse(
        request=request,
        name="drivers/add.html",
        context={"user": user},
    )


@router.post("/drivers/add", response_class=HTMLResponse)
def add_driver_submit(
    request: Request,
    name: str = Form(...),
    phone: Optional[str] = Form(None),
    license_number: str = Form(...),
    license_category: Optional[str] = Form("Commercial"),
    license_expiry: Optional[str] = Form(None),
    safety_score: Optional[str] = Form("100"),
    incident_count: Optional[str] = Form("0"),
    safety_notes: Optional[str] = Form(None),
    status: str = Form("Available"),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can add drivers.")

    clean_lic = license_number.strip()
    if db.query(Driver).filter(Driver.license_number == clean_lic).first():
        return templates.TemplateResponse(
            request=request,
            name="drivers/add.html",
            context={"user": user, "error": f"License number '{clean_lic}' already exists."},
            status_code=400,
        )

    driver = Driver(
        name=name.strip(),
        phone=phone.strip() if phone else None,
        license_number=clean_lic,
        license_category=license_category.strip() if license_category else "Commercial",
        license_expiry=_parse_date(license_expiry),
        safety_score=_parse_float(safety_score, 100.0),
        incident_count=_parse_int(incident_count, 0),
        safety_notes=safety_notes.strip() if safety_notes else None,
        status=status,
    )
    db.add(driver)
    db.commit()
    return RedirectResponse(url="/drivers", status_code=303)


@router.get("/drivers/{driver_id}/edit", response_class=HTMLResponse)
def edit_driver_page(driver_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can edit drivers.")

    driver = db.query(Driver).filter(Driver.id == driver_id).first()
    if not driver:
        return templates.TemplateResponse(
            request=request, name="404.html", context={"user": user}, status_code=404
        )
    return templates.TemplateResponse(
        request=request,
        name="drivers/edit.html",
        context={"user": user, "driver": driver},
    )


@router.post("/drivers/{driver_id}/edit", response_class=HTMLResponse)
def edit_driver_submit(
    driver_id: int,
    request: Request,
    name: str = Form(...),
    phone: Optional[str] = Form(None),
    license_number: str = Form(...),
    license_category: Optional[str] = Form("Commercial"),
    license_expiry: Optional[str] = Form(None),
    safety_score: Optional[str] = Form("100"),
    incident_count: Optional[str] = Form("0"),
    safety_notes: Optional[str] = Form(None),
    status: str = Form("Available"),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can edit drivers.")

    driver = db.query(Driver).filter(Driver.id == driver_id).first()
    if not driver:
        return templates.TemplateResponse(
            request=request, name="404.html", context={"user": user}, status_code=404
        )

    clean_lic = license_number.strip()
    dup = (
        db.query(Driver)
        .filter(Driver.license_number == clean_lic, Driver.id != driver_id)
        .first()
    )
    if dup:
        return templates.TemplateResponse(
            request=request,
            name="drivers/edit.html",
            context={
                "user": user,
                "driver": driver,
                "error": f"License number '{clean_lic}' already exists.",
            },
            status_code=400,
        )

    if status != "On Trip" and _driver_has_active_trip(db, driver_id):
        return templates.TemplateResponse(
            request=request,
            name="drivers/edit.html",
            context={
                "user": user,
                "driver": driver,
                "error": "Cannot change driver status while assigned to an active trip.",
            },
            status_code=400,
        )

    driver.name = name.strip()
    driver.phone = phone.strip() if phone else None
    driver.license_number = clean_lic
    driver.license_category = license_category.strip() if license_category else "Commercial"
    driver.license_expiry = _parse_date(license_expiry)
    driver.safety_score = _parse_float(safety_score, 100.0)
    driver.incident_count = _parse_int(incident_count, 0)
    driver.safety_notes = safety_notes.strip() if safety_notes else None
    driver.status = status
    db.commit()
    return RedirectResponse(url="/drivers", status_code=303)


@router.post("/drivers/{driver_id}/delete")
def delete_driver_submit(driver_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can delete drivers.")

    driver = db.query(Driver).filter(Driver.id == driver_id).first()
    if driver:
        if driver.status == "On Trip" or _driver_has_active_trip(db, driver_id):
            return RedirectResponse(
                url="/drivers?error=Cannot+delete+a+driver+currently+On+Trip",
                status_code=303,
            )
        delete_driver_record(db, driver)
    return RedirectResponse(url="/drivers", status_code=303)


# ---------------- TRIPS ----------------


@router.get("/trips", response_class=HTMLResponse)
def trips_list_page(
    request: Request,
    status: Optional[str] = None,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    query = db.query(Trip)
    if status and status != "All":
        query = query.filter(Trip.status == status)
    trips = query.order_by(Trip.id.desc()).all()

    return templates.TemplateResponse(
        request=request,
        name="trips/list.html",
        context={
            "user": user,
            "trips": trips,
            "selected_status": status or "All",
            "error": error,
        },
    )


@router.get("/trips/create", response_class=HTMLResponse)
def create_trip_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
    drivers = db.query(Driver).order_by(Driver.name).all()
    return templates.TemplateResponse(
        request=request,
        name="trips/create.html",
        context={
            "user": user,
            "vehicles": vehicles,
            "drivers": drivers,
            "today": date.today(),
        },
    )


@router.post("/trips/create", response_class=HTMLResponse)
def create_trip_submit(
    request: Request,
    vehicle_id: int = Form(...),
    driver_id: int = Form(...),
    source: str = Form(...),
    destination: str = Form(...),
    cargo_weight: Optional[str] = Form("0"),
    distance: Optional[str] = Form("0"),
    status: str = Form("Running"),
    scheduled_start: Optional[str] = Form(None),
    scheduled_end: Optional[str] = Form(None),
    toll_cost: Optional[str] = Form("0"),
    revenue: Optional[str] = Form("0"),
    notes: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    try:
        payload = TripCreate(
            vehicle_id=vehicle_id,
            driver_id=driver_id,
            source=source,
            destination=destination,
            cargo_weight=_parse_float(cargo_weight, 0.0),
            distance=_parse_float(distance, 0.0),
            status=status,
            scheduled_start=_parse_datetime(scheduled_start),
            scheduled_end=_parse_datetime(scheduled_end),
            toll_cost=_parse_float(toll_cost, 0.0),
            revenue=_parse_float(revenue, 0.0),
            notes=notes.strip() if notes else None,
        )
        trip, err = create_trip_service(db, payload)
    except Exception as exc:
        trip, err = None, str(exc)

    if err:
        vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
        drivers = db.query(Driver).order_by(Driver.name).all()
        return templates.TemplateResponse(
            request=request,
            name="trips/create.html",
            context={
                "user": user,
                "vehicles": vehicles,
                "drivers": drivers,
                "today": date.today(),
                "error": err,
            },
            status_code=400,
        )

    return RedirectResponse(url=f"/trips/{trip.id}", status_code=303)


@router.get("/trips/{trip_id}", response_class=HTMLResponse)
def trip_details_page(
    trip_id: int,
    request: Request,
    error: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        return templates.TemplateResponse(
            request=request, name="404.html", context={"user": user}, status_code=404
        )
    return templates.TemplateResponse(
        request=request,
        name="trips/details.html",
        context={"user": user, "trip": trip, "error": error},
    )


@router.post("/trips/{trip_id}/dispatch")
def dispatch_trip_submit(trip_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    trip, err = dispatch_trip_service(db, trip_id)
    if err:
        trip_obj = db.query(Trip).filter(Trip.id == trip_id).first()
        if not trip_obj:
            return RedirectResponse(url="/trips", status_code=303)
        return templates.TemplateResponse(
            request=request,
            name="trips/details.html",
            context={"user": user, "trip": trip_obj, "error": err},
            status_code=400,
        )
    return RedirectResponse(url=f"/trips/{trip_id}", status_code=303)


@router.post("/trips/{trip_id}/complete")
def complete_trip_submit(
    trip_id: int,
    request: Request,
    end_odometer: Optional[str] = Form(None),
    fuel_used: Optional[str] = Form(None),
    fuel_cost: Optional[str] = Form(None),
    toll_cost: Optional[str] = Form(None),
    revenue: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    trip, err = complete_trip_service(
        db=db,
        trip_id=trip_id,
        end_odometer=_parse_float(end_odometer),
        fuel_used=_parse_float(fuel_used),
        fuel_cost=_parse_float(fuel_cost),
        toll_cost=_parse_float(toll_cost),
        revenue=_parse_float(revenue),
    )
    if err:
        trip_obj = db.query(Trip).filter(Trip.id == trip_id).first()
        if not trip_obj:
            return RedirectResponse(url="/trips", status_code=303)
        return templates.TemplateResponse(
            request=request,
            name="trips/details.html",
            context={"user": user, "trip": trip_obj, "error": err},
            status_code=400,
        )
    return RedirectResponse(url=f"/trips/{trip_id}", status_code=303)


@router.post("/trips/{trip_id}/cancel")
def cancel_trip_submit(trip_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    _, err = cancel_trip_service(db, trip_id)
    if err:
        trip_obj = db.query(Trip).filter(Trip.id == trip_id).first()
        if not trip_obj:
            return RedirectResponse(url="/trips", status_code=303)
        return templates.TemplateResponse(
            request=request,
            name="trips/details.html",
            context={"user": user, "trip": trip_obj, "error": err},
            status_code=400,
        )
    return RedirectResponse(url=f"/trips/{trip_id}", status_code=303)


@router.post("/trips/{trip_id}/delete")
def delete_trip_submit(trip_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can delete trips.")

    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if trip:
        if trip.status in ("Running", "Dispatched"):
            return RedirectResponse(
                url="/trips?error=Cannot+delete+a+running+trip",
                status_code=303,
            )
        delete_trip_record(db, trip)
    return RedirectResponse(url="/trips", status_code=303)


# ---------------- MAINTENANCE ----------------


@router.get("/maintenance", response_class=HTMLResponse)
def maintenance_list_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    records = db.query(Maintenance).order_by(Maintenance.id.desc()).all()
    alerts = get_maintenance_alerts(db, days=30)
    return templates.TemplateResponse(
        request=request,
        name="maintenance/list.html",
        context={
            "user": user,
            "maintenance": records,
            "alerts": alerts,
            "today": date.today(),
        },
    )


@router.get("/maintenance/create", response_class=HTMLResponse)
def create_maintenance_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
    return templates.TemplateResponse(
        request=request,
        name="maintenance/create.html",
        context={"user": user, "vehicles": vehicles, "today": date.today()},
    )


@router.post("/maintenance/create", response_class=HTMLResponse)
def create_maintenance_submit(
    request: Request,
    vehicle_id: int = Form(...),
    service_type: str = Form("Routine Service"),
    description: Optional[str] = Form(None),
    service_date: Optional[str] = Form(None),
    next_service_date: Optional[str] = Form(None),
    cost: Optional[str] = Form("0"),
    status: str = Form("Pending"),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    try:
        payload = MaintenanceCreate(
            vehicle_id=vehicle_id,
            service_type=service_type,
            description=description.strip() if description else None,
            service_date=_parse_date(service_date) or date.today(),
            next_service_date=_parse_date(next_service_date),
            cost=_parse_float(cost, 0.0),
            status=status,
        )
        _, err = create_maintenance_service(db, payload)
    except Exception as exc:
        err = str(exc)
    if err:
        vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
        return templates.TemplateResponse(
            request=request,
            name="maintenance/create.html",
            context={"user": user, "vehicles": vehicles, "today": date.today(), "error": err},
            status_code=400,
        )
    return RedirectResponse(url="/maintenance", status_code=303)


@router.post("/maintenance/{maintenance_id}/complete")
def complete_maintenance_submit(maintenance_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    complete_maintenance_service(db, maintenance_id)
    return RedirectResponse(url="/maintenance", status_code=303)


@router.post("/maintenance/{maintenance_id}/delete")
def delete_maintenance_submit(maintenance_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can delete maintenance records.")

    delete_maintenance_service(db, maintenance_id)
    return RedirectResponse(url="/maintenance", status_code=303)


# ---------------- FUEL ----------------


@router.get("/fuel", response_class=HTMLResponse)
def fuel_list_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    fuels = db.query(Fuel).order_by(Fuel.date.desc(), Fuel.id.desc()).all()
    total_litres = round(sum(float(f.quantity or 0.0) for f in fuels), 2)
    total_cost = round(sum(float(f.cost or 0.0) for f in fuels), 2)
    avg_cost = round(total_cost / total_litres, 2) if total_litres > 0 else 0.0

    return templates.TemplateResponse(
        request=request,
        name="fuel/list.html",
        context={
            "user": user,
            "fuels": fuels,
            "total_litres": total_litres,
            "total_cost": total_cost,
            "avg_cost": avg_cost,
        },
    )


@router.get("/fuel/add", response_class=HTMLResponse)
def add_fuel_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
    trips = db.query(Trip).order_by(Trip.id.desc()).limit(25).all()
    return templates.TemplateResponse(
        request=request,
        name="fuel/add.html",
        context={"user": user, "vehicles": vehicles, "trips": trips, "today": date.today()},
    )


@router.post("/fuel/add", response_class=HTMLResponse)
def add_fuel_submit(
    request: Request,
    vehicle_id: int = Form(...),
    trip_id: Optional[str] = Form(None),
    quantity: float = Form(...),
    cost: float = Form(...),
    odometer: Optional[str] = Form(None),
    station: Optional[str] = Form(None),
    date_val: Optional[str] = Form(None, alias="date"),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    fuel_date = _parse_date(date_val) or date.today()
    odo_val = _parse_float(odometer)
    trip_id_int = _parse_int(trip_id)

    try:
        payload = FuelCreate(
            vehicle_id=vehicle_id,
            trip_id=trip_id_int,
            quantity=quantity,
            cost=cost,
            odometer=odo_val,
            station=station.strip() if station else None,
            date=fuel_date,
        )
    except Exception as exc:
        vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
        trips = db.query(Trip).order_by(Trip.id.desc()).limit(25).all()
        return templates.TemplateResponse(
            request=request,
            name="fuel/add.html",
            context={"user": user, "vehicles": vehicles, "trips": trips, "error": str(exc)},
            status_code=400,
        )

    _, err, status_code = create_fuel_service(db, payload)
    if err:
        vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
        trips = db.query(Trip).order_by(Trip.id.desc()).limit(25).all()
        return templates.TemplateResponse(
            request=request,
            name="fuel/add.html",
            context={"user": user, "vehicles": vehicles, "trips": trips, "error": err},
            status_code=status_code,
        )
    return RedirectResponse(url="/fuel", status_code=303)


@router.post("/fuel/{fuel_id}/delete")
def delete_fuel_submit(fuel_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can delete fuel records.")

    delete_fuel_service(db, fuel_id)
    return RedirectResponse(url="/fuel", status_code=303)


# ---------------- EXPENSES ----------------


@router.get("/expenses", response_class=HTMLResponse)
def expenses_list_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    expenses = db.query(Expense).order_by(Expense.date.desc(), Expense.id.desc()).all()
    breakdown = get_expense_breakdown(db)
    return templates.TemplateResponse(
        request=request,
        name="expenses/list.html",
        context={
            "user": user,
            "expenses": expenses,
            "breakdown": breakdown,
        },
    )


@router.get("/expenses/add", response_class=HTMLResponse)
def add_expense_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
    return templates.TemplateResponse(
        request=request,
        name="expenses/add.html",
        context={"user": user, "vehicles": vehicles, "today": date.today()},
    )


@router.post("/expenses/add", response_class=HTMLResponse)
def add_expense_submit(
    request: Request,
    category: str = Form(...),
    vehicle_id: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    amount: float = Form(...),
    date_val: Optional[str] = Form(None, alias="date"),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    if amount < 0:
        vehicles = db.query(Vehicle).order_by(Vehicle.vehicle_number).all()
        return templates.TemplateResponse(
            request=request,
            name="expenses/add.html",
            context={"user": user, "vehicles": vehicles, "error": "Amount cannot be negative."},
            status_code=400,
        )

    expense = Expense(
        vehicle_id=_parse_int(vehicle_id),
        category=category.strip(),
        description=description.strip() if description else None,
        amount=amount,
        date=_parse_date(date_val) or date.today(),
        source_type="manual",
    )
    db.add(expense)
    db.commit()
    return RedirectResponse(url="/expenses", status_code=303)


@router.post("/expenses/{expense_id}/delete")
def delete_expense_submit(expense_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_manager_or_admin(user):
        return _forbidden(request, user, "Only Admin or Manager can delete expenses.")

    expense = db.query(Expense).filter(Expense.id == expense_id).first()
    if expense:
        db.delete(expense)
        db.commit()
    return RedirectResponse(url="/expenses", status_code=303)


# ---------------- REPORTS ----------------


@router.get("/reports", response_class=HTMLResponse)
def reports_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    analytics = get_reports_analytics(db)
    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={
            "user": user,
            **analytics,
        },
    )


# ---------------- USERS (ADMIN RBAC) ----------------


@router.get("/users", response_class=HTMLResponse)
def users_list_page(
    request: Request,
    error: Optional[str] = None,
    success: Optional[str] = None,
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_admin(user):
        return _forbidden(request, user, "Only Administrators can access User Management.")

    users = db.query(User).order_by(User.id.asc()).all()
    return templates.TemplateResponse(
        request=request,
        name="users/list.html",
        context={
            "user": user,
            "users": users,
            "roles": VALID_ROLES,
            "error": error,
            "success": success,
        },
    )


@router.post("/users/create")
def users_create_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form("Staff"),
    full_name: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_admin(user):
        return _forbidden(request, user, "Only Administrators can create users.")

    clean_email = email.strip().lower()
    if not clean_email or "@" not in clean_email:
        return RedirectResponse(url="/users?error=Invalid+email+address", status_code=303)
    if db.query(User).filter(User.email == clean_email).first():
        return RedirectResponse(url="/users?error=Email+already+exists", status_code=303)

    pwd_error = validate_password_strength(password)
    if pwd_error:
        return RedirectResponse(url="/users?error=Password+must+be+4+to+72+bytes", status_code=303)

    chosen_role = role if role in VALID_ROLES else "Staff"
    new_user = User(
        email=clean_email,
        password=hash_password(password),
        role=chosen_role,
        full_name=full_name.strip() if full_name else None,
        is_active=1,
    )
    db.add(new_user)
    db.commit()
    return RedirectResponse(url="/users?success=User+created", status_code=303)


@router.post("/users/{target_id}/role")
def users_update_role_submit(
    target_id: int,
    request: Request,
    role: str = Form(...),
    is_active: int = Form(1),
    db: Session = Depends(get_db),
):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_admin(user):
        return _forbidden(request, user, "Only Administrators can update users.")

    target = db.query(User).filter(User.id == target_id).first()
    if target:
        if target.id == user.id and is_active == 0:
            return RedirectResponse(
                url="/users?error=Cannot+deactivate+your+own+account",
                status_code=303,
            )
        next_role = role if role in VALID_ROLES else target.role
        next_active = 1 if is_active else 0
        if would_remove_last_active_admin(db, target, new_role=next_role, new_is_active=next_active):
            return RedirectResponse(
                url="/users?error=Cannot+demote+or+deactivate+the+last+active+Admin",
                status_code=303,
            )
        target.role = next_role
        target.is_active = next_active
        db.commit()
    return RedirectResponse(url="/users?success=User+updated", status_code=303)


@router.post("/users/{target_id}/delete")
def users_delete_submit(target_id: int, request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir
    if not _is_admin(user):
        return _forbidden(request, user, "Only Administrators can delete users.")

    if target_id == user.id:
        return RedirectResponse(
            url="/users?error=Cannot+delete+your+own+account",
            status_code=303,
        )

    target = db.query(User).filter(User.id == target_id).first()
    if target:
        if would_remove_last_active_admin(db, target, new_is_active=0):
            return RedirectResponse(
                url="/users?error=Cannot+delete+the+last+active+Admin",
                status_code=303,
            )
        db.delete(target)
        db.commit()
    return RedirectResponse(url="/users?success=User+deleted", status_code=303)


# ---------------- PROFILE ----------------


@router.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request, db: Session = Depends(get_db)):
    user, redir = _require_web_user(request, db)
    if redir:
        return redir

    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={"user": user},
    )
