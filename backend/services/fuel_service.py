from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from backend.model import Fuel, Trip, Vehicle
from backend.services.expense_service import delete_source_expense, sync_source_expense


def _build_fuel_description(fuel: Fuel, vehicle: Vehicle) -> str:
    desc = f"Fuel ({fuel.quantity} L) for {vehicle.vehicle_number}"
    if fuel.station:
        desc += f" at {fuel.station}"
    return desc


def create_fuel_service(db: Session, data) -> tuple[Optional[Fuel], Optional[str], int]:
    vehicle = db.query(Vehicle).filter(Vehicle.id == data.vehicle_id).first()
    if not vehicle:
        return None, "Vehicle not found", 404

    trip_id = getattr(data, "trip_id", None)
    if trip_id is not None:
        trip = db.query(Trip).filter(Trip.id == trip_id).first()
        if not trip:
            return None, "Trip not found", 404
        if trip.vehicle_id != vehicle.id:
            return None, "Selected trip does not belong to the selected vehicle.", 400

    payload = data.model_dump()
    if not payload.get("date"):
        payload["date"] = date.today()
    if payload.get("station"):
        payload["station"] = payload["station"].strip()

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
        description=_build_fuel_description(fuel, vehicle),
        vehicle_id=vehicle.id,
        trip_id=fuel.trip_id,
    )

    db.commit()
    db.refresh(fuel)
    return fuel, None, 200


def update_fuel_service(db: Session, fuel_id: int, data) -> tuple[Optional[Fuel], Optional[str], int]:
    fuel = db.query(Fuel).filter(Fuel.id == fuel_id).first()
    if not fuel:
        return None, "Fuel record not found", 404

    values = data.model_dump(exclude_unset=True)
    if "trip_id" in values and values["trip_id"] is not None:
        trip = db.query(Trip).filter(Trip.id == values["trip_id"]).first()
        if not trip:
            return None, "Trip not found", 404
        if trip.vehicle_id != fuel.vehicle_id:
            return None, "Selected trip does not belong to this vehicle.", 400

    if "station" in values and values["station"]:
        values["station"] = values["station"].strip()

    for key, value in values.items():
        setattr(fuel, key, value)

    vehicle = db.query(Vehicle).filter(Vehicle.id == fuel.vehicle_id).first()
    if vehicle:
        if fuel.odometer is not None and fuel.odometer > (vehicle.odometer or 0.0):
            vehicle.odometer = fuel.odometer
        sync_source_expense(
            db=db,
            source_type="fuel",
            source_id=fuel.id,
            category="Fuel",
            amount=fuel.cost,
            expense_date=fuel.date,
            description=_build_fuel_description(fuel, vehicle),
            vehicle_id=vehicle.id,
            trip_id=fuel.trip_id,
        )

    db.commit()
    db.refresh(fuel)
    return fuel, None, 200


def delete_fuel_service(db: Session, fuel_id: int) -> tuple[bool, Optional[str]]:
    fuel = db.query(Fuel).filter(Fuel.id == fuel_id).first()
    if not fuel:
        return False, "Fuel record not found"

    delete_source_expense(db, "fuel", fuel.id)
    db.delete(fuel)
    db.commit()
    return True, None
