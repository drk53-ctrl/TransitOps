from datetime import date
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.auth import get_current_user, require_roles
from backend.database import get_db
from backend.model import Expense, Fuel, Trip, User
from backend.schemas import TripCompleteRequest, TripCreate, TripOut, TripUpdate
from backend.services.expense_service import delete_source_expense, sync_source_expense
from backend.services.trip_service import (
    cancel_trip_service,
    complete_trip_service,
    create_trip_service,
    dispatch_trip_service,
    get_active_trips_service,
    get_completed_trips_service,
)

router = APIRouter(
    prefix="/api/trips",
    tags=["Trips"],
)


def delete_trip_record(db: Session, trip: Trip) -> None:
    """Cleanly remove or unlink trip-referenced records before deleting a trip."""
    delete_source_expense(db, "trip_toll", trip.id)
    db.query(Fuel).filter(Fuel.trip_id == trip.id).update(
        {"trip_id": None}, synchronize_session=False
    )
    db.query(Expense).filter(Expense.trip_id == trip.id).update(
        {"trip_id": None}, synchronize_session=False
    )
    db.delete(trip)
    db.commit()


@router.get("", response_model=list[TripOut])
def get_trips(
    status: Optional[str] = None,
    vehicle_id: Optional[int] = None,
    driver_id: Optional[int] = None,
    search: Optional[str] = None,
    limit: Optional[int] = None,
    offset: int = 0,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(Trip)
    if status and status != "All":
        query = query.filter(Trip.status == status)
    if vehicle_id is not None:
        query = query.filter(Trip.vehicle_id == vehicle_id)
    if driver_id is not None:
        query = query.filter(Trip.driver_id == driver_id)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(or_(Trip.source.ilike(term), Trip.destination.ilike(term)))
    query = query.order_by(Trip.id.desc())
    if offset > 0:
        query = query.offset(offset)
    if limit is not None and limit > 0:
        query = query.limit(limit)
    return query.all()


@router.get("/status/active", response_model=list[TripOut])
def get_active_trips(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return get_active_trips_service(db)


@router.get("/status/completed", response_model=list[TripOut])
def get_completed_trips(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return get_completed_trips_service(db)


@router.get("/{trip_id}", response_model=TripOut)
def get_trip(
    trip_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    return trip


@router.post("", response_model=TripOut)
def create_trip(
    data: TripCreate,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    trip, err = create_trip_service(db, data)
    if err:
        raise HTTPException(status_code=400, detail=err)
    return trip


@router.post("/{trip_id}/dispatch", response_model=TripOut)
def dispatch_trip(
    trip_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    trip, err = dispatch_trip_service(db, trip_id)
    if err:
        status_code = 404 if err == "Trip not found." else 400
        raise HTTPException(status_code=status_code, detail=err)
    return trip


@router.post("/{trip_id}/complete", response_model=TripOut)
def complete_trip(
    trip_id: int,
    body: Optional[TripCompleteRequest] = Body(default=None),
    end_odometer: Optional[float] = None,
    fuel_used: Optional[float] = None,
    fuel_cost: Optional[float] = None,
    toll_cost: Optional[float] = None,
    revenue: Optional[float] = None,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    trip, err = complete_trip_service(
        db=db,
        trip_id=trip_id,
        end_odometer=body.end_odometer if body and body.end_odometer is not None else end_odometer,
        fuel_used=body.fuel_used if body and body.fuel_used is not None else fuel_used,
        fuel_cost=body.fuel_cost if body and body.fuel_cost is not None else fuel_cost,
        toll_cost=body.toll_cost if body and body.toll_cost is not None else toll_cost,
        revenue=body.revenue if body and body.revenue is not None else revenue,
    )
    if err:
        status_code = 404 if err == "Trip not found." else 400
        raise HTTPException(status_code=status_code, detail=err)
    return trip


@router.post("/{trip_id}/cancel", response_model=TripOut)
def cancel_trip(
    trip_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    trip, err = cancel_trip_service(db, trip_id)
    if err:
        status_code = 404 if err == "Trip not found." else 400
        raise HTTPException(status_code=status_code, detail=err)
    return trip


@router.put("/{trip_id}", response_model=TripOut)
def update_trip(
    trip_id: int,
    data: TripUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    values = data.model_dump(exclude_unset=True)
    for key, value in values.items():
        setattr(trip, key, value)

    if "toll_cost" in values:
        sync_source_expense(
            db=db,
            source_type="trip_toll",
            source_id=trip.id,
            category="Tolls",
            amount=trip.toll_cost,
            expense_date=(trip.end_time or trip.start_time or date.today()).date()
            if hasattr(trip.end_time or trip.start_time, "date")
            else date.today(),
            description=f"Trip #{trip.id} tolls ({trip.source} -> {trip.destination})",
            vehicle_id=trip.vehicle_id,
            trip_id=trip.id,
        )

    db.commit()
    db.refresh(trip)
    return trip


@router.delete("/{trip_id}")
def delete_trip(
    trip_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin", "Manager")),
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    if trip.status in ("Running", "Dispatched"):
        raise HTTPException(status_code=400, detail="Cannot delete a currently running trip. Cancel or complete it first.")

    delete_trip_record(db, trip)
    return {"message": "Trip deleted successfully."}
