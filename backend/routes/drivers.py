from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import Driver, Expense, Fuel, Trip, User
from backend.schemas import DriverCreate, DriverOut, DriverUpdate

ALLOWED_DRIVER_STATUSES = ("Available", "On Trip", "Inactive")

router = APIRouter(
    prefix="/api/drivers",
    tags=["Drivers"],
)


def _driver_has_active_trip(db: Session, driver_id: int) -> bool:
    return (
        db.query(Trip.id)
        .filter(Trip.driver_id == driver_id, Trip.status.in_(["Running", "Dispatched"]))
        .first()
        is not None
    )


def delete_driver_record(db: Session, driver: Driver) -> None:
    """Safely detach trip-linked fuel/expense references before deleting a driver."""
    trip_ids = [row[0] for row in db.query(Trip.id).filter(Trip.driver_id == driver.id).all()]
    if trip_ids:
        db.query(Fuel).filter(Fuel.trip_id.in_(trip_ids)).update(
            {"trip_id": None}, synchronize_session=False
        )
        db.query(Expense).filter(Expense.trip_id.in_(trip_ids)).update(
            {"trip_id": None}, synchronize_session=False
        )
    db.flush()
    db.delete(driver)
    db.commit()


@router.get("", response_model=list[DriverOut])
def get_drivers(
    status: Optional[str] = None,
    search: Optional[str] = None,
    limit: Optional[int] = None,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(Driver)
    if status and status != "All":
        query = query.filter(Driver.status == status)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Driver.name.ilike(term),
                Driver.license_number.ilike(term),
                Driver.phone.ilike(term),
            )
        )
    query = query.order_by(Driver.id.desc())
    if offset > 0:
        query = query.offset(offset)
    if limit is not None and limit > 0:
        query = query.limit(limit)
    return query.all()


@router.get("/status/available", response_model=list[DriverOut])
def available_drivers(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return (
        db.query(Driver)
        .filter(
            Driver.status == "Available",
            Driver.license_expiry >= date.today(),
        )
        .all()
    )


@router.get("/status/on-trip", response_model=list[DriverOut])
def busy_drivers(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return db.query(Driver).filter(Driver.status == "On Trip").all()


@router.get("/license/expired", response_model=list[DriverOut])
def expired_licenses(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return (
        db.query(Driver)
        .filter((Driver.license_expiry < date.today()) | (Driver.license_expiry.is_(None)))
        .all()
    )


@router.get("/license/expiring", response_model=list[DriverOut])
def expiring_licenses(
    days: int = 30,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    today = date.today()
    limit = today + timedelta(days=days)
    return (
        db.query(Driver)
        .filter(Driver.license_expiry >= today, Driver.license_expiry <= limit)
        .all()
    )


@router.get("/{driver_id}", response_model=DriverOut)
def get_driver(
    driver_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    driver = db.query(Driver).filter(Driver.id == driver_id).first()
    if not driver:
        raise HTTPException(status_code=404, detail="Driver not found")
    return driver


@router.post("", response_model=DriverOut)
def create_driver(
    data: DriverCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    existing = (
        db.query(Driver)
        .filter(Driver.license_number == data.license_number.strip())
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="License number already exists.")

    payload = data.model_dump()
    payload["license_number"] = payload["license_number"].strip()
    driver = Driver(**payload)
    db.add(driver)
    db.commit()
    db.refresh(driver)
    return driver


@router.put("/{driver_id}", response_model=DriverOut)
def update_driver(
    driver_id: int,
    data: DriverUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    driver = db.query(Driver).filter(Driver.id == driver_id).first()
    if not driver:
        raise HTTPException(status_code=404, detail="Driver not found")

    values = data.model_dump(exclude_unset=True)
    if "status" in values and values["status"] is not None:
        if values["status"] != "On Trip" and _driver_has_active_trip(db, driver_id):
            raise HTTPException(
                status_code=400,
                detail="Cannot change driver status while assigned to an active trip.",
            )
    if "license_number" in values and values["license_number"]:
        clean_lic = values["license_number"].strip()
        dup = (
            db.query(Driver)
            .filter(Driver.license_number == clean_lic, Driver.id != driver_id)
            .first()
        )
        if dup:
            raise HTTPException(status_code=400, detail="License number already exists.")
        values["license_number"] = clean_lic

    for key, value in values.items():
        setattr(driver, key, value)

    db.commit()
    db.refresh(driver)
    return driver


@router.put("/{driver_id}/status")
def update_driver_status(
    driver_id: int,
    status: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    if status not in ALLOWED_DRIVER_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Allowed: {ALLOWED_DRIVER_STATUSES}",
        )
    driver = db.query(Driver).filter(Driver.id == driver_id).first()
    if not driver:
        raise HTTPException(status_code=404, detail="Driver not found")
    if status != "On Trip" and _driver_has_active_trip(db, driver_id):
        raise HTTPException(
            status_code=400,
            detail="Cannot change driver status while assigned to an active trip.",
        )

    driver.status = status
    db.commit()
    return {"message": "Driver status updated successfully."}


@router.delete("/{driver_id}")
def delete_driver(
    driver_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    driver = db.query(Driver).filter(Driver.id == driver_id).first()
    if not driver:
        raise HTTPException(status_code=404, detail="Driver not found")

    if driver.status == "On Trip" or _driver_has_active_trip(db, driver_id):
        raise HTTPException(
            status_code=400,
            detail="Cannot delete a driver who is currently On Trip.",
        )

    delete_driver_record(db, driver)
    return {"message": "Driver deleted successfully."}
