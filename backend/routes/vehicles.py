from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import User, Vehicle
from backend.schemas import VehicleCreate, VehicleOut, VehicleUpdate

router = APIRouter(
    prefix="/api/vehicles",
    tags=["Vehicles"],
)


@router.get("", response_model=list[VehicleOut])
def get_vehicles(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return db.query(Vehicle).order_by(Vehicle.id.desc()).all()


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
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")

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

    if vehicle.status == "On Trip":
        raise HTTPException(
            status_code=400,
            detail="Cannot delete a vehicle that is currently On Trip.",
        )

    db.delete(vehicle)
    db.commit()
    return {"message": "Vehicle deleted successfully."}
