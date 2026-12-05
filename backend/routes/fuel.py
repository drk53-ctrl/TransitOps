from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import Fuel, User, Vehicle
from backend.schemas import FuelCreate, FuelOut, FuelUpdate
from backend.services.fuel_service import (
    create_fuel_service,
    delete_fuel_service,
    update_fuel_service,
)

router = APIRouter(
    prefix="/api/fuel",
    tags=["Fuel"],
)


@router.get("", response_model=list[FuelOut])
def get_fuel_records(
    vehicle_id: Optional[int] = None,
    limit: Optional[int] = None,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(Fuel)
    if vehicle_id is not None:
        query = query.filter(Fuel.vehicle_id == vehicle_id)
    query = query.order_by(Fuel.date.desc(), Fuel.id.desc())
    if offset > 0:
        query = query.offset(offset)
    if limit is not None and limit > 0:
        query = query.limit(limit)
    return query.all()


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
    fuel, err, status_code = create_fuel_service(db, data)
    if err:
        raise HTTPException(status_code=status_code, detail=err)
    return fuel


@router.put("/{fuel_id}", response_model=FuelOut)
def update_fuel(
    fuel_id: int,
    data: FuelUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    fuel, err, status_code = update_fuel_service(db, fuel_id, data)
    if err:
        raise HTTPException(status_code=status_code, detail=err)
    return fuel


@router.delete("/{fuel_id}")
def delete_fuel(
    fuel_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    ok, err = delete_fuel_service(db, fuel_id)
    if not ok:
        raise HTTPException(status_code=404, detail=err)
    return {"message": "Fuel record deleted successfully."}
