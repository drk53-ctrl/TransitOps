from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import Fuel, User, Vehicle
from backend.schemas import FuelCreate, FuelOut, FuelUpdate
from backend.services.expense_service import delete_source_expense, sync_source_expense

router = APIRouter(
    prefix="/api/fuel",
    tags=["Fuel"],
)


@router.get("", response_model=list[FuelOut])
def get_fuel_records(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return db.query(Fuel).order_by(Fuel.id.desc()).all()


@router.get("/today", response_model=list[FuelOut])
def today_fuel(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return db.query(Fuel).filter(Fuel.date == date.today()).all()


@router.get("/stats/total-cost")
def total_fuel_cost(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    records = db.query(Fuel).all()
    total = sum(float(fuel.cost or 0.0) for fuel in records)
    return {"total_fuel_cost": round(total, 2)}


@router.get("/stats/total-litres")
def total_fuel_quantity(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    records = db.query(Fuel).all()
    total = sum(float(fuel.quantity or 0.0) for fuel in records)
    return {"total_litres": round(total, 2)}


@router.get("/vehicle/{vehicle_id}", response_model=list[FuelOut])
def vehicle_fuel_history(
    vehicle_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    return (
        db.query(Fuel)
        .filter(Fuel.vehicle_id == vehicle_id)
        .order_by(Fuel.date.desc())
        .all()
    )


@router.get("/{fuel_id}", response_model=FuelOut)
def get_fuel(
    fuel_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    fuel = db.query(Fuel).filter(Fuel.id == fuel_id).first()
    if not fuel:
        raise HTTPException(status_code=404, detail="Fuel record not found")
    return fuel


@router.post("", response_model=FuelOut)
def create_fuel(
    data: FuelCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    vehicle = db.query(Vehicle).filter(Vehicle.id == data.vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    payload = data.model_dump()
    if not payload.get("date"):
        payload["date"] = date.today()

    fuel = Fuel(**payload)
    db.add(fuel)
    db.flush()

    if fuel.odometer is not None and fuel.odometer > (vehicle.odometer or 0.0):
        vehicle.odometer = fuel.odometer

    sync_source_expense(
        db=db,
        source_type="fuel",
        source_id=fuel.id,
        category="Fuel",
        amount=fuel.cost,
        expense_date=fuel.date,
        description=f"Fuel ({fuel.quantity} L) for {vehicle.vehicle_number}"
        + (f" at {fuel.station}" if fuel.station else ""),
        vehicle_id=vehicle.id,
        trip_id=fuel.trip_id,
    )

    db.commit()
    db.refresh(fuel)
    return fuel


@router.put("/{fuel_id}", response_model=FuelOut)
def update_fuel(
    fuel_id: int,
    data: FuelUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    fuel = db.query(Fuel).filter(Fuel.id == fuel_id).first()
    if not fuel:
        raise HTTPException(status_code=404, detail="Fuel record not found")

    values = data.model_dump(exclude_unset=True)
    for key, value in values.items():
        setattr(fuel, key, value)

    vehicle = db.query(Vehicle).filter(Vehicle.id == fuel.vehicle_id).first()
    if vehicle:
        sync_source_expense(
            db=db,
            source_type="fuel",
            source_id=fuel.id,
            category="Fuel",
            amount=fuel.cost,
            expense_date=fuel.date,
            description=f"Fuel ({fuel.quantity} L) for {vehicle.vehicle_number}"
            + (f" at {fuel.station}" if fuel.station else ""),
            vehicle_id=vehicle.id,
            trip_id=fuel.trip_id,
        )

    db.commit()
    db.refresh(fuel)
    return fuel


@router.delete("/{fuel_id}")
def delete_fuel(
    fuel_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    fuel = db.query(Fuel).filter(Fuel.id == fuel_id).first()
    if not fuel:
        raise HTTPException(status_code=404, detail="Fuel record not found")

    delete_source_expense(db, "fuel", fuel.id)
    db.delete(fuel)
    db.commit()
    return {"message": "Fuel record deleted successfully."}
