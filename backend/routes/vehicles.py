from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import Expense, Fuel, Trip, User, Vehicle
from backend.schemas import VehicleCreate, VehicleOut, VehicleUpdate

ALLOWED_VEHICLE_STATUSES = ("Available", "On Trip", "Maintenance", "Inactive")

router = APIRouter(
    prefix="/api/vehicles",
    tags=["Vehicles"],
)


def _has_active_trip(db: Session, vehicle_id: int) -> bool:
    return (
        db.query(Trip.id)
        .filter(Trip.vehicle_id == vehicle_id, Trip.status.in_(["Running", "Dispatched"]))
        .first()
        is not None
    )


def delete_vehicle_record(db: Session, vehicle: Vehicle) -> None:
    """Safely detach non-cascaded or cross-table FK references before deleting a vehicle."""
    trip_ids = [row[0] for row in db.query(Trip.id).filter(Trip.vehicle_id == vehicle.id).all()]
    if trip_ids:
        db.query(Fuel).filter(Fuel.trip_id.in_(trip_ids)).update(
            {"trip_id": None}, synchronize_session=False
        )
        db.query(Expense).filter(Expense.trip_id.in_(trip_ids)).update(
            {"trip_id": None}, synchronize_session=False
        )
    db.query(Expense).filter(Expense.vehicle_id == vehicle.id).update(
        {"vehicle_id": None}, synchronize_session=False
    )
    db.flush()
    db.delete(vehicle)
    db.commit()


@router.get("", response_model=list[VehicleOut])
def get_vehicles(
    status: Optional[str] = None,
    search: Optional[str] = None,
    limit: Optional[int] = None,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(Vehicle)
    if status and status != "All":
        query = query.filter(Vehicle.status == status)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Vehicle.vehicle_number.ilike(term),
                Vehicle.vehicle_type.ilike(term),
                Vehicle.model.ilike(term),
            )
        )
    query = query.order_by(Vehicle.id.desc())
    if offset > 0:
        query = query.offset(offset)
    if limit is not None and limit > 0:
        query = query.limit(limit)
    return query.all()


@router.get("/status/available", response_model=list[VehicleOut])
def available_vehicles(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return db.query(Vehicle).filter(Vehicle.status == "Available").all()


@router.get("/status/maintenance", response_model=list[VehicleOut])
def maintenance_vehicles(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return db.query(Vehicle).filter(Vehicle.status == "Maintenance").all()


@router.get("/{vehicle_id}", response_model=VehicleOut)
def get_vehicle(
    vehicle_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    return vehicle


@router.post("", response_model=VehicleOut)
def create_vehicle(
    data: VehicleCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    existing = (
        db.query(Vehicle)
        .filter(Vehicle.vehicle_number == data.vehicle_number.strip())
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Vehicle number already exists.")

    payload = data.model_dump()
    payload["vehicle_number"] = payload["vehicle_number"].strip()
    vehicle = Vehicle(**payload)
    db.add(vehicle)
    db.commit()
    db.refresh(vehicle)
    return vehicle


@router.put("/{vehicle_id}", response_model=VehicleOut)
def update_vehicle(
    vehicle_id: int,
    data: VehicleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    values = data.model_dump(exclude_unset=True)
    if "status" in values and values["status"] is not None:
        if values["status"] != "On Trip" and _has_active_trip(db, vehicle_id):
            raise HTTPException(
                status_code=400,
                detail="Cannot change vehicle status while it has an active trip.",
            )
    if "vehicle_number" in values and values["vehicle_number"]:
        clean_num = values["vehicle_number"].strip()
        dup = (
            db.query(Vehicle)
            .filter(Vehicle.vehicle_number == clean_num, Vehicle.id != vehicle_id)
            .first()
        )
        if dup:
            raise HTTPException(status_code=400, detail="Vehicle number already exists.")
        values["vehicle_number"] = clean_num

    for key, value in values.items():
        setattr(vehicle, key, value)

    db.commit()
    db.refresh(vehicle)
    return vehicle


@router.put("/{vehicle_id}/status")
def update_vehicle_status(
    vehicle_id: int,
    status: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    if status not in ALLOWED_VEHICLE_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Allowed: {ALLOWED_VEHICLE_STATUSES}",
        )
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    if status != "On Trip" and _has_active_trip(db, vehicle_id):
        raise HTTPException(
            status_code=400,
            detail="Cannot change vehicle status while it has an active trip.",
        )

    vehicle.status = status
    db.commit()
    return {"message": "Vehicle status updated successfully."}


@router.delete("/{vehicle_id}")
def delete_vehicle(
    vehicle_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    if vehicle.status == "On Trip" or _has_active_trip(db, vehicle_id):
        raise HTTPException(
            status_code=400,
            detail="Cannot delete a vehicle that is currently On Trip.",
        )

    delete_vehicle_record(db, vehicle)
    return {"message": "Vehicle deleted successfully."}
